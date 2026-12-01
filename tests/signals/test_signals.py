"""
Tests for the Signal layer (tassall/signals/signals.py).

Test structure mirrors tests/indicators/test_lbp.py and test_indicators.py.

All tests build minimal synthetic IndicatorData — the IndicatorLayer is NOT
called from here (unit tests, not integration tests).

Conventions:
  - np.allclose() for float comparisons, never pytest.approx on Series
  - Label-based NaN injection (df.loc[date, ticker] = np.nan)
  - One class per logical group
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date
from statistics import median
from time import perf_counter

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import IndicatorData, SignalData

# ---------------------------------------------------------------------------
# These imports assume the module is installed / on sys.path as in the project.
# Adjust if running standalone.
# ---------------------------------------------------------------------------
from tassall.signals.signals import (
    SignalLayer,
    _compute_asset_signal,
    _compute_possession_signal,
    _extract_scores,
    _possession_breadth_comparison,
    _possession_comparison,
    _select_top_n,
)

# ===========================================================================
# Shared test helpers
# ===========================================================================

_ME_DATES = pd.date_range("2020-01-31", periods=6, freq="ME")


def _make_scores_df(data: dict, dates=None) -> pd.DataFrame:
    """Build a flat (date × ticker) scores DataFrame."""
    if dates is None:
        dates = _ME_DATES
    return pd.DataFrame(data, index=dates)


def _legacy_select_top_n(
    scores: pd.DataFrame,
    weighting: str,
    n: int,
) -> list[list[str | None]]:
    """Pre-vectorization selection loop retained only as a benchmark oracle."""
    ascending = weighting == "RANK"
    rows: list[list[str | None]] = []
    for _, row in scores.iterrows():
        available = row.dropna()
        sorted_tickers = available.sort_values(ascending=ascending).index.tolist()
        filled: list[str | None] = list(sorted_tickers[:n])
        filled += [None] * (n - len(filled))
        rows.append(filled)
    return rows


def _median_call_seconds(
    callback: Callable[[], object], repetitions: int = 50
) -> float:
    timings: list[float] = []
    for _ in range(repetitions):
        started = perf_counter()
        callback()
        timings.append(perf_counter() - started)
    return median(timings)


def _make_indicator_df(scores: pd.DataFrame) -> pd.DataFrame:
    """
    Wrap a flat scores DataFrame in MultiIndex columns (ticker, "lbp_score")
    to match the IndicatorData contract.
    """
    cols = pd.MultiIndex.from_tuples(
        [(ticker, "lbp_score") for ticker in scores.columns],
        names=["ticker", "indicator"],
    )
    return pd.DataFrame(scores.values, index=scores.index, columns=cols)


def _make_indicator_data(
    possession_scores: dict | None = None,
    offensive_scores: dict | None = None,
    defensive_scores: dict | None = None,
    dates=None,
    trading_frequency: str = "ME",
) -> IndicatorData:
    """
    Build a minimal IndicatorData for testing.

    Any universe left as None gets a single-ticker dummy to satisfy the contract.
    """
    if dates is None:
        dates = _ME_DATES

    def _build(data):
        flat = _make_scores_df(data, dates)
        return _make_indicator_df(flat)

    possession_df = _build(
        possession_scores or {"SPY": [0.1] * len(dates), "CASHX": [0.0] * len(dates)}
    )
    offensive_df = _build(offensive_scores or {"SPY": [0.1] * len(dates)})
    defensive_df = _build(defensive_scores or {"AGG": [0.05] * len(dates)})

    return IndicatorData(
        by_universe={
            "possession": possession_df,
            "offensive": offensive_df,
            "defensive": defensive_df,
        },
        trading_frequency=trading_frequency,
    )


def _make_model(
    possession_tickers=None,
    offensive_tickers=None,
    defensive_tickers=None,
    rf_ticker="CASHX",
    lbp_weighting="PERF",
    num_assets=1,
    num_defensive_assets=1,
    possession_mode="ABSOLUTE",
    possession_breadth_threshold=1,
):
    """
    Build a minimal Model-like namespace for signal tests.
    Uses SimpleNamespace to avoid needing a full Model dataclass import in tests.

    possession_tickers sentinel behaviour:
      - None (default) → resolves to ["SPY"] (explicit path, safe default)
      - []             → derived possession; caller MUST include all offensive
                         tickers in their possession_scores dict, because that
                         is what the Indicator layer actually produces.
    """
    from types import SimpleNamespace

    from tassall.contracts import LbpConfig, TaaConfig

    def _tc(ticker):
        return SimpleNamespace(ticker=ticker)

    resolved_possession = (
        possession_tickers if possession_tickers is not None else ["SPY"]
    )

    lbp_cfg = LbpConfig(
        lengths=[12], units=["M"], weights=[100], weighting=lbp_weighting
    )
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
        num_defensive_assets=num_defensive_assets,
        start_date=date(1900, 1, 1),
        indicators=["LBP"],
    )


# ===========================================================================
# TestExtractScores
# ===========================================================================


class TestExtractScores:
    def test_extracts_flat_columns(self):
        scores = _make_scores_df(
            {"SPY": [0.1, 0.2], "AGG": [0.05, 0.08]}, dates=_ME_DATES[:2]
        )
        indicator_df = _make_indicator_df(scores)
        result = _extract_scores(indicator_df)

        assert list(result.columns) == ["SPY", "AGG"]
        assert result.shape == (2, 2)
        assert np.allclose(result["SPY"].values, [0.1, 0.2])

    def test_preserves_index(self):
        scores = _make_scores_df({"SPY": [0.1]}, dates=_ME_DATES[:1])
        indicator_df = _make_indicator_df(scores)
        result = _extract_scores(indicator_df)
        assert result.index.equals(_ME_DATES[:1])

    def test_nan_preserved(self):
        scores = _make_scores_df({"SPY": [0.1, np.nan]}, dates=_ME_DATES[:2])
        indicator_df = _make_indicator_df(scores)
        result = _extract_scores(indicator_df)
        assert pd.isna(result.loc[_ME_DATES[1], "SPY"])


# ===========================================================================
# TestPossessionSignal — PERF mode
# ===========================================================================


class TestPossessionSignalPerf:
    def test_any_asset_beats_rf_goes_offensive(self):
        """Any asset score > rf → offensive."""
        dates = _ME_DATES[:3]
        scores = _make_scores_df(
            {"SPY": [0.10, 0.05, 0.03], "CASHX": [0.02, 0.06, 0.01]},
            dates=dates,
        )
        # Row 0: SPY(0.10) > CASHX(0.02) → offensive
        # Row 1: SPY(0.05) < CASHX(0.06) → defensive
        # Row 2: SPY(0.03) > CASHX(0.01) → offensive
        asset = scores[["SPY"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "PERF", dates)

        assert result.iloc[0] == "offensive"
        assert result.iloc[1] == "defensive"
        assert result.iloc[2] == "offensive"
        assert winners.loc[dates[0]].to_dict() == {"CASHX": False, "SPY": True}
        assert winners.loc[dates[1]].to_dict() == {"CASHX": True, "SPY": False}

    def test_all_assets_below_rf_goes_defensive(self):
        dates = _ME_DATES[:2]
        scores = _make_scores_df(
            {"SPY": [0.01, 0.02], "EFA": [0.00, 0.01], "CASHX": [0.05, 0.05]},
            dates=dates,
        )
        asset = scores[["SPY", "EFA"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "PERF", dates)
        assert (result == "defensive").all()
        assert winners["CASHX"].all()
        assert not winners[["SPY", "EFA"]].to_numpy().any()

    def test_multiple_possession_assets_any_wins(self):
        """If one of two possession assets beats rf, go offensive."""
        dates = _ME_DATES[:1]
        scores = _make_scores_df(
            {"A": [0.01], "B": [0.10], "CASHX": [0.05]}, dates=dates
        )
        asset = scores[["A", "B"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "PERF", dates)
        assert result.iloc[0] == "offensive"
        assert winners.loc[dates[0]].to_dict() == {
            "CASHX": False,
            "A": False,
            "B": True,
        }

    def test_nan_asset_does_not_count_as_beating_rf(self):
        """NaN asset score should not trigger offensive."""
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"SPY": [np.nan], "CASHX": [0.02]}, dates=dates)
        asset = scores[["SPY"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "PERF", dates)
        assert result.iloc[0] == "defensive"
        assert winners.loc[dates[0]].to_dict() == {"CASHX": True, "SPY": False}

    def test_asset_exactly_equal_to_rf_goes_defensive(self):
        """Strict greater-than: equal score does not beat rf."""
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"SPY": [0.05], "CASHX": [0.05]}, dates=dates)
        asset = scores[["SPY"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "PERF", dates)
        assert result.iloc[0] == "defensive"
        assert winners.loc[dates[0]].to_dict() == {"CASHX": True, "SPY": False}


# ===========================================================================
# TestPossessionSignal — RANK mode
# ===========================================================================


class TestPossessionSignalRank:
    def test_lower_rank_score_beats_rf(self):
        """RANK mode: asset_score < rf_score → beats rf → offensive."""
        dates = _ME_DATES[:2]
        scores = _make_scores_df({"SPY": [1.0, 3.0], "CASHX": [2.0, 2.0]}, dates=dates)
        # Row 0: SPY(1.0) < CASHX(2.0) → offensive
        # Row 1: SPY(3.0) > CASHX(2.0) → defensive
        asset = scores[["SPY"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "RANK", dates)
        assert result.iloc[0] == "offensive"
        assert result.iloc[1] == "defensive"
        assert winners.loc[dates[0]].to_dict() == {"CASHX": False, "SPY": True}
        assert winners.loc[dates[1]].to_dict() == {"CASHX": True, "SPY": False}

    def test_all_assets_worse_rank_goes_defensive(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df(
            {"SPY": [3.0], "EFA": [4.0], "CASHX": [2.0]}, dates=dates
        )
        asset = scores[["SPY", "EFA"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "RANK", dates)
        assert result.iloc[0] == "defensive"
        assert winners.loc[dates[0]].to_dict() == {
            "CASHX": True,
            "SPY": False,
            "EFA": False,
        }

    def test_rank_equal_goes_defensive(self):
        """Strict less-than: equal rank score does not beat rf."""
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"SPY": [2.0], "CASHX": [2.0]}, dates=dates)
        asset = scores[["SPY"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "RANK", dates)
        assert result.iloc[0] == "defensive"
        assert winners.loc[dates[0]].to_dict() == {"CASHX": True, "SPY": False}


# ===========================================================================
# TestPossessionSignal — all-NaN row handling
# ===========================================================================


class TestPossessionSignalNaN:
    def test_all_nan_row_produces_nan(self):
        dates = _ME_DATES[:2]
        scores = _make_scores_df(
            {"SPY": [0.1, np.nan], "CASHX": [0.02, np.nan]}, dates=dates
        )
        asset = scores[["SPY"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "PERF", dates)
        assert result.iloc[0] == "offensive"
        assert pd.isna(result.iloc[1])
        assert not winners.loc[dates[1]].any()

    def test_all_nan_row_emits_warning(self, caplog):
        import logging

        dates = _ME_DATES[:1]
        scores = _make_scores_df({"SPY": [np.nan], "CASHX": [np.nan]}, dates=dates)
        asset = scores[["SPY"]]
        rf = scores[["CASHX"]]
        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            _possession_comparison(asset, rf, "PERF", dates)
        assert "all NaN" in caplog.text.lower() or "no data" in caplog.text.lower()

    def test_partial_nan_asset_uses_available_asset(self):
        """One of two assets is NaN — the available one still triggers offensive."""
        dates = _ME_DATES[:1]
        scores = _make_scores_df(
            {"SPY": [np.nan], "EFA": [0.10], "CASHX": [0.02]}, dates=dates
        )
        asset = scores[["SPY", "EFA"]]
        rf = scores[["CASHX"]]
        result, winners = _possession_comparison(asset, rf, "PERF", dates)
        assert result.iloc[0] == "offensive"
        assert winners.loc[dates[0]].to_dict() == {
            "CASHX": False,
            "SPY": False,
            "EFA": True,
        }

    @pytest.mark.parametrize("weighting", ["PERF", "RANK"])
    def test_partial_rf_row_has_no_faithful_winner(self, weighting):
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"SPY": [0.10], "CASHX": [np.nan]}, dates=dates)

        result, winners = _possession_comparison(
            scores[["SPY"]], scores[["CASHX"]], weighting, dates
        )

        assert result.iloc[0] == "defensive"
        assert not winners.loc[dates[0]].any()


# ===========================================================================
# TestPossessionSignal — derived possession (empty possession_tickers)
# ===========================================================================


class TestPossessionDerived:
    def test_rf_asset_overlap_uses_deduplicated_rf_role(self):
        dates = _ME_DATES[:2]
        indicators = _make_indicator_data(
            possession_scores={"CASHX": [0.05, 0.05], "SPY": [0.01, 0.10]},
            offensive_scores={"CASHX": [0.05, 0.05], "SPY": [0.01, 0.10]},
            dates=dates,
        )
        model = _make_model(
            possession_tickers=[],
            offensive_tickers=["CASHX", "SPY"],
            rf_ticker="CASHX",
        )

        result = SignalLayer().compute(indicators, model)
        winners = result.possession_winners

        assert winners is not None
        assert list(winners.columns) == ["CASHX", "SPY"]
        assert winners.loc[dates[0]].to_dict() == {"CASHX": True, "SPY": False}
        assert winners.loc[dates[1]].to_dict() == {"CASHX": False, "SPY": True}

    def test_derived_possession_uses_offensive_tickers(self):
        """When possession_tickers is empty, offensive_tickers drive Gate 1."""
        dates = _ME_DATES[:2]
        # SPY beats CASHX on row 0, not row 1
        possession_scores = {
            "SPY": [0.10, 0.01],
            "CASHX": [0.02, 0.05],
        }
        indicators = _make_indicator_data(
            possession_scores=possession_scores,
            offensive_scores={"SPY": [0.10, 0.01]},
            dates=dates,
        )
        model = _make_model(
            possession_tickers=[],  # empty → derived
            offensive_tickers=["SPY"],
            rf_ticker="CASHX",
            lbp_weighting="PERF",
        )
        result, _ = _compute_possession_signal(indicators, model)
        assert result.loc[dates[0], "next_possession"] == "offensive"
        assert result.loc[dates[1], "next_possession"] == "defensive"

    def test_explicit_possession_tickers_override_offensive(self):
        """When possession_tickers is set, only those tickers drive Gate 1."""
        dates = _ME_DATES[:2]
        # POSS beats CASHX on row 0; SPY beats CASHX on row 1 but POSS does not
        possession_scores = {
            "POSS": [0.10, 0.01],
            "SPY": [0.01, 0.10],
            "CASHX": [0.05, 0.05],
        }
        indicators = _make_indicator_data(
            possession_scores=possession_scores,
            offensive_scores={"SPY": [0.01, 0.10]},
            dates=dates,
        )
        model = _make_model(
            possession_tickers=["POSS"],  # explicit
            offensive_tickers=["SPY"],
            rf_ticker="CASHX",
            lbp_weighting="PERF",
        )
        result, _ = _compute_possession_signal(indicators, model)
        assert result.loc[dates[0], "next_possession"] == "offensive"
        assert result.loc[dates[1], "next_possession"] == "defensive"


# ===========================================================================
# TestOffensiveSignal
# ===========================================================================


class TestOffensiveSignal:
    def test_single_asset_perf(self):
        dates = _ME_DATES[:3]
        offensive_scores = {"SPY": [0.1, 0.05, 0.08]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY"], lbp_weighting="PERF", num_assets=1
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert list(result.columns) == ["next_asset_1"]
        assert (result["next_asset_1"] == "SPY").all()

    def test_best_asset_perf_highest_wins(self):
        dates = _ME_DATES[:2]
        offensive_scores = {"SPY": [0.10, 0.03], "EFA": [0.05, 0.12]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA"], lbp_weighting="PERF", num_assets=1
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert result.loc[dates[0], "next_asset_1"] == "SPY"  # 0.10 > 0.05
        assert result.loc[dates[1], "next_asset_1"] == "EFA"  # 0.12 > 0.03

    def test_best_asset_rank_lowest_wins(self):
        dates = _ME_DATES[:2]
        offensive_scores = {"SPY": [2.0, 1.0], "EFA": [1.0, 2.0]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA"], lbp_weighting="RANK", num_assets=1
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert result.loc[dates[0], "next_asset_1"] == "EFA"  # 1.0 < 2.0
        assert result.loc[dates[1], "next_asset_1"] == "SPY"  # 1.0 < 2.0

    def test_top_n_perf(self):
        dates = _ME_DATES[:1]
        offensive_scores = {"SPY": [0.10], "EFA": [0.07], "EEM": [0.04]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA", "EEM"], lbp_weighting="PERF", num_assets=2
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert list(result.columns) == ["next_asset_1", "next_asset_2"]
        assert result.loc[dates[0], "next_asset_1"] == "SPY"
        assert result.loc[dates[0], "next_asset_2"] == "EFA"

    def test_top_n_rank(self):
        dates = _ME_DATES[:1]
        offensive_scores = {"SPY": [1.0], "EFA": [2.0], "EEM": [3.0]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA", "EEM"], lbp_weighting="RANK", num_assets=2
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert result.loc[dates[0], "next_asset_1"] == "SPY"  # rank 1.0 lowest
        assert result.loc[dates[0], "next_asset_2"] == "EFA"  # rank 2.0 next

    def test_slot_empty_when_fewer_assets_than_n(self):
        """If only 1 non-NaN asset exists and num_assets=2, slot 2 is NaN."""
        dates = _ME_DATES[:1]
        offensive_scores = {"SPY": [0.10], "EFA": [np.nan]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA"], lbp_weighting="PERF", num_assets=2
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert result.loc[dates[0], "next_asset_1"] == "SPY"
        assert pd.isna(result.loc[dates[0], "next_asset_2"])


# ===========================================================================
# TestDefensiveSignal
# ===========================================================================


class TestDefensiveSignal:
    def test_single_asset_defensive(self):
        dates = _ME_DATES[:3]
        defensive_scores = {"AGG": [0.05, 0.04, 0.06]}
        indicators = _make_indicator_data(
            defensive_scores=defensive_scores, dates=dates
        )
        model = _make_model(
            defensive_tickers=["AGG"], lbp_weighting="PERF", num_assets=1
        )
        result = _compute_asset_signal(indicators, model, "defensive")
        assert list(result.columns) == ["next_asset_1"]
        assert (result["next_asset_1"] == "AGG").all()

    def test_best_defensive_asset_perf(self):
        dates = _ME_DATES[:2]
        defensive_scores = {"AGG": [0.05, 0.02], "SHY": [0.02, 0.07]}
        indicators = _make_indicator_data(
            defensive_scores=defensive_scores, dates=dates
        )
        model = _make_model(
            defensive_tickers=["AGG", "SHY"], lbp_weighting="PERF", num_assets=1
        )
        result = _compute_asset_signal(indicators, model, "defensive")
        assert result.loc[dates[0], "next_asset_1"] == "AGG"
        assert result.loc[dates[1], "next_asset_1"] == "SHY"

    def test_best_defensive_asset_rank(self):
        dates = _ME_DATES[:2]
        defensive_scores = {"AGG": [1.0, 2.0], "SHY": [2.0, 1.0]}
        indicators = _make_indicator_data(
            defensive_scores=defensive_scores, dates=dates
        )
        model = _make_model(
            defensive_tickers=["AGG", "SHY"], lbp_weighting="RANK", num_assets=1
        )
        result = _compute_asset_signal(indicators, model, "defensive")
        assert result.loc[dates[0], "next_asset_1"] == "AGG"
        assert result.loc[dates[1], "next_asset_1"] == "SHY"

    def test_defensive_top_n(self):
        dates = _ME_DATES[:1]
        defensive_scores = {"AGG": [0.06], "SHY": [0.04], "BIL": [0.02]}
        indicators = _make_indicator_data(
            defensive_scores=defensive_scores, dates=dates
        )
        model = _make_model(
            defensive_tickers=["AGG", "SHY", "BIL"],
            lbp_weighting="PERF",
            num_assets=2,
            num_defensive_assets=2,
        )
        result = _compute_asset_signal(indicators, model, "defensive")
        assert result.loc[dates[0], "next_asset_1"] == "AGG"
        assert result.loc[dates[0], "next_asset_2"] == "SHY"

    @pytest.mark.parametrize(
        ("num_assets", "num_defensive_assets", "offensive_width", "defensive_width"),
        [(2, 1, 2, 1), (1, 3, 1, 3)],
    )
    def test_role_widths_are_independent(
        self,
        num_assets,
        num_defensive_assets,
        offensive_width,
        defensive_width,
    ):
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            offensive_scores={"SPY": [0.3], "EFA": [0.2], "EEM": [0.1]},
            defensive_scores={"AGG": [0.3], "SHY": [0.2], "BIL": [0.1]},
            dates=dates,
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA", "EEM"],
            defensive_tickers=["AGG", "SHY", "BIL"],
            num_assets=num_assets,
            num_defensive_assets=num_defensive_assets,
        )

        offensive = _compute_asset_signal(indicators, model, "offensive")
        defensive = _compute_asset_signal(indicators, model, "defensive")

        assert len(offensive.columns) == offensive_width
        assert len(defensive.columns) == defensive_width

    def test_defensive_top_one_matches_first_slot_of_top_two(self):
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            defensive_scores={"AGG": [0.2], "SHY": [0.4], "BIL": [0.1]},
            dates=dates,
        )
        top_one = _compute_asset_signal(
            indicators,
            _make_model(num_assets=2, num_defensive_assets=1),
            "defensive",
        )
        top_two = _compute_asset_signal(
            indicators,
            _make_model(num_assets=2, num_defensive_assets=2),
            "defensive",
        )

        assert top_one.iloc[0, 0] == top_two.iloc[0, 0]


# ===========================================================================
# TestNaNHandling
# ===========================================================================


class TestNaNHandling:
    def test_all_nan_offensive_row_produces_all_none_slots(self, caplog):
        import logging

        dates = _ME_DATES[:2]
        offensive_scores = {"SPY": [0.1, np.nan], "EFA": [0.05, np.nan]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA"], lbp_weighting="PERF", num_assets=1
        )

        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            result = _compute_asset_signal(indicators, model, "offensive")

        assert result.loc[dates[0], "next_asset_1"] == "SPY"
        assert pd.isna(result.loc[dates[1], "next_asset_1"])
        assert len(caplog.records) > 0

    def test_partial_nan_row_uses_available_tickers(self):
        """NaN ticker is excluded; remaining ticker fills the slot."""
        dates = _ME_DATES[:1]
        offensive_scores = {"SPY": [np.nan], "EFA": [0.08]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA"], lbp_weighting="PERF", num_assets=1
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert result.loc[dates[0], "next_asset_1"] == "EFA"

    def test_full_index_preserved_when_rows_are_nan(self):
        """Output DataFrame always has the same number of rows as input."""
        dates = _ME_DATES[:4]
        offensive_scores = {
            "SPY": [0.1, np.nan, 0.05, np.nan],
            "EFA": [0.05, np.nan, 0.08, np.nan],
        }
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA"], lbp_weighting="PERF", num_assets=1
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert len(result) == 4

    def test_nan_injection_by_label(self):
        """Confirm label-based NaN injection works as expected in test setup."""
        dates = _ME_DATES[:3]
        offensive_scores = {"SPY": [0.1, 0.2, 0.3]}
        flat = _make_scores_df(offensive_scores, dates=dates)
        flat.loc[dates[1], "SPY"] = np.nan
        assert pd.isna(flat.loc[dates[1], "SPY"])
        assert not pd.isna(flat.loc[dates[0], "SPY"])
        assert not pd.isna(flat.loc[dates[2], "SPY"])


# ===========================================================================
# TestSelectTopN — unit tests for the core ranking helper
# ===========================================================================


class TestSelectTopN:
    def test_perf_single_asset(self):
        dates = _ME_DATES[:2]
        scores = _make_scores_df({"SPY": [0.1, 0.2]}, dates=dates)
        result = _select_top_n(scores, "PERF", 1, "offensive")
        assert result == [["SPY"], ["SPY"]]

    def test_perf_picks_highest(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"A": [0.3], "B": [0.1], "C": [0.2]}, dates=dates)
        result = _select_top_n(scores, "PERF", 2, "offensive")
        assert result[0][0] == "A"
        assert result[0][1] == "C"

    def test_rank_picks_lowest(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"A": [3.0], "B": [1.0], "C": [2.0]}, dates=dates)
        result = _select_top_n(scores, "RANK", 2, "offensive")
        assert result[0][0] == "B"
        assert result[0][1] == "C"

    def test_insufficient_non_nan_with_k_at_least_n(self):
        """Only 1 non-NaN ticker, num_assets=3 → 1 filled, 2 None."""
        dates = _ME_DATES[:1]
        scores = _make_scores_df(
            {"A": [0.1], "B": [np.nan], "C": [np.nan]}, dates=dates
        )
        result = _select_top_n(scores, "PERF", 3, "offensive")
        assert result[0][0] == "A"
        assert result[0][1] is None
        assert result[0][2] is None

    def test_n_greater_than_column_count_pads_to_full_width(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"A": [0.2], "B": [0.1]}, dates=dates)

        result = _select_top_n(scores, "PERF", 5, "offensive")

        assert result == [["A", "B", None, None, None]]

    def test_empty_columns_preserve_width_and_gap_logging(self, caplog):
        dates = _ME_DATES[:2]
        scores = pd.DataFrame(index=dates)
        start_date = date(2020, 2, 1)

        with caplog.at_level(logging.DEBUG, logger="tassall.signals"):
            result = _select_top_n(
                scores, "PERF", 2, "offensive", start_date=start_date
            )

        assert result == [[None, None], [None, None]]
        messages = [record.getMessage() for record in caplog.records]
        assert any("1 warmup row(s)" in message for message in messages)
        assert any("1 live-period row(s)" in message for message in messages)

    def test_in_range_tie_preserves_membership(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df(
            {"A": [0.4], "B": [0.3], "C": [0.3], "D": [0.1]}, dates=dates
        )

        result = _select_top_n(scores, "PERF", 3, "offensive")

        assert set(result[0]) == {"A", "B", "C"}

    def test_underfilled_tie_preserves_membership_and_padding(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"A": [0.3], "B": [0.3], "C": [np.nan]}, dates=dates)

        result = _select_top_n(scores, "PERF", 3, "offensive")

        assert set(result[0][:-1]) == {"A", "B"}
        assert result[0][-1] is None

    def test_cutoff_tie_selects_correct_boundary_group_count(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df(
            {"A": [0.4], "B": [0.3], "C": [0.3], "D": [0.1]}, dates=dates
        )

        result = _select_top_n(scores, "PERF", 2, "offensive")[0]

        assert "A" in result
        assert len(set(result) & {"B", "C"}) == 1

    def test_single_slot_shared_best_is_cutoff_tie(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"A": [0.4], "B": [0.4], "C": [0.1]}, dates=dates)

        result = _select_top_n(scores, "PERF", 1, "offensive")[0]

        assert len(result) == 1
        assert result[0] in {"A", "B"}

    def test_all_nan_returns_all_none(self, caplog):
        import logging

        dates = _ME_DATES[:1]
        scores = _make_scores_df({"A": [np.nan], "B": [np.nan]}, dates=dates)
        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            result = _select_top_n(scores, "PERF", 2, "offensive")
        assert result == [[None, None]]
        assert len(caplog.records) > 0

    def test_invalid_weighting_raises(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"A": [0.1]}, dates=dates)
        with pytest.raises(ValueError, match="Unknown lbp_weighting"):
            _select_top_n(scores, "BOGUS", 1, "offensive")

    def test_output_length_matches_input_rows(self):
        dates = _ME_DATES[:5]
        scores = _make_scores_df({"A": [0.1, 0.2, 0.3, 0.4, 0.5]}, dates=dates)
        result = _select_top_n(scores, "PERF", 1, "offensive")
        assert len(result) == 5


class TestSelectTopNPerformance:
    def test_vectorized_median_is_faster_than_legacy_loop(self):
        rng = np.random.default_rng(161)
        dates = pd.date_range("1960-01-31", periods=700, freq="ME")
        scores = pd.DataFrame(
            rng.normal(size=(700, 20)),
            index=dates,
            columns=[f"TICKER_{i}" for i in range(20)],
        )

        _legacy_select_top_n(scores, "PERF", 5)
        _select_top_n(scores, "PERF", 5, "offensive")

        legacy_median = _median_call_seconds(
            lambda: _legacy_select_top_n(scores, "PERF", 5)
        )
        vectorized_median = _median_call_seconds(
            lambda: _select_top_n(scores, "PERF", 5, "offensive")
        )

        assert vectorized_median < legacy_median


# ===========================================================================
# TestSignalData — contract shape and types
# ===========================================================================


class TestSignalDataContract:
    def _run(self, lbp_weighting="PERF", num_assets=1):
        dates = _ME_DATES
        indicators = _make_indicator_data(
            possession_scores={"SPY": [0.1] * 6, "CASHX": [0.02] * 6},
            offensive_scores={"SPY": [0.1] * 6, "EFA": [0.05] * 6},
            defensive_scores={"AGG": [0.04] * 6},
            dates=dates,
        )
        model = _make_model(
            possession_tickers=[
                "SPY"
            ],  # explicit; possession_scores only has SPY + CASHX
            offensive_tickers=["SPY", "EFA"],
            defensive_tickers=["AGG"],
            rf_ticker="CASHX",
            lbp_weighting=lbp_weighting,
            num_assets=num_assets,
        )
        return SignalLayer().compute(indicators, model)

    def test_returns_signal_data(self):
        result = self._run()
        assert isinstance(result, SignalData)

    def test_trading_frequency_carried_forward(self):
        result = self._run()
        assert result.trading_frequency == "ME"

    def test_by_universe_keys(self):
        result = self._run()
        assert set(result.by_universe.keys()) == {
            "possession",
            "offensive",
            "defensive",
        }

    def test_possession_column_name(self):
        result = self._run()
        assert "next_possession" in result.by_universe["possession"].columns

    def test_possession_values_are_strings(self):
        result = self._run()
        poss = result.by_universe["possession"]["next_possession"].dropna()
        assert poss.isin(["offensive", "defensive"]).all()

    def test_offensive_column_names_single(self):
        result = self._run(num_assets=1)
        assert list(result.by_universe["offensive"].columns) == ["next_asset_1"]

    def test_offensive_column_names_multi(self):
        result = self._run(num_assets=2)
        assert list(result.by_universe["offensive"].columns) == [
            "next_asset_1",
            "next_asset_2",
        ]

    def test_defensive_column_names_single(self):
        result = self._run(num_assets=1)
        assert list(result.by_universe["defensive"].columns) == ["next_asset_1"]

    def test_index_length_consistent(self):
        result = self._run()
        n = len(_ME_DATES)
        for universe, df in result.by_universe.items():
            assert len(df) == n, f"{universe} DataFrame has wrong row count"

    def test_index_dates_consistent(self):
        result = self._run()
        for universe, df in result.by_universe.items():
            assert df.index.equals(_ME_DATES), f"{universe} index mismatch"

    def test_no_decision_log_field(self):
        """decision_log was removed from SignalData — confirm it is absent."""
        result = self._run()
        assert not hasattr(result, "decision_log")


# ===========================================================================
# TestEdgeCases
# ===========================================================================


class TestEdgeCases:
    def test_single_date_single_asset(self):
        """Minimal possible input — one date, one offensive asset."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"SPY": [0.1], "CASHX": [0.02]},
            offensive_scores={"SPY": [0.1]},
            defensive_scores={"AGG": [0.04]},
            dates=dates,
        )
        model = _make_model(
            possession_tickers=[],
            offensive_tickers=["SPY"],
            defensive_tickers=["AGG"],
            rf_ticker="CASHX",
            lbp_weighting="PERF",
            num_assets=1,
        )
        result = SignalLayer().compute(indicators, model)
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "offensive"
        )
        assert result.by_universe["offensive"].loc[dates[0], "next_asset_1"] == "SPY"
        assert result.by_universe["defensive"].loc[dates[0], "next_asset_1"] == "AGG"

    def test_invalid_lbp_weighting_raises(self):
        dates = _ME_DATES[:1]
        scores = _make_scores_df({"SPY": [0.1], "CASHX": [0.02]}, dates=dates)
        asset = scores[["SPY"]]
        rf = scores[["CASHX"]]
        with pytest.raises(ValueError, match="Unknown lbp_weighting"):
            _possession_comparison(asset, rf, "INVALID", dates)

    def test_missing_rf_ticker_raises(self):
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"SPY": [0.1], "CASHX": [0.02]},
            dates=dates,
        )
        model = _make_model(rf_ticker="MISSING_RF")
        with pytest.raises(ValueError, match="missing from IndicatorData"):
            _compute_possession_signal(indicators, model)

    def test_weekly_trading_frequency_carried_forward(self):
        dates = pd.date_range("2020-01-03", periods=4, freq="W-FRI")
        indicators = _make_indicator_data(
            possession_scores={"SPY": [0.1] * 4, "CASHX": [0.02] * 4},
            offensive_scores={"SPY": [0.1] * 4},
            defensive_scores={"AGG": [0.04] * 4},
            dates=dates,
            trading_frequency="W-FRI",
        )
        model = _make_model(
            offensive_tickers=["SPY"],
            rf_ticker="CASHX",
            lbp_weighting="PERF",
            num_assets=1,
        )
        result = SignalLayer().compute(indicators, model)
        assert result.trading_frequency == "W-FRI"
        assert len(result.by_universe["possession"]) == 4

    def test_num_assets_larger_than_universe_size(self):
        """num_assets=5 but only 2 offensive tickers — slots 3-5 should be NaN."""
        dates = _ME_DATES[:1]
        offensive_scores = {"SPY": [0.1], "EFA": [0.05]}
        indicators = _make_indicator_data(
            offensive_scores=offensive_scores, dates=dates
        )
        model = _make_model(
            offensive_tickers=["SPY", "EFA"], lbp_weighting="PERF", num_assets=5
        )
        result = _compute_asset_signal(indicators, model, "offensive")
        assert result.loc[dates[0], "next_asset_1"] == "SPY"
        assert result.loc[dates[0], "next_asset_2"] == "EFA"
        for slot in ["next_asset_3", "next_asset_4", "next_asset_5"]:
            assert pd.isna(result.loc[dates[0], slot])


# ===========================================================================
# TestPossessionBreadthMode
# ===========================================================================


class TestPossessionBreadthMode:
    """Tests for BREADTH possession mode (BAA/VAA-style canary logic)."""

    def _make_breadth_model(self, possession_tickers, threshold=1):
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
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.05], "BND": [-0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=1)
        result = SignalLayer().compute(indicators, model)
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "offensive"
        )
        assert result.possession_winners is not None
        assert list(result.possession_winners.columns) == ["VWO", "BND"]
        assert result.possession_winners.index.equals(
            result.by_universe["possession"].index
        )
        assert result.possession_winners.loc[dates[0]].to_dict() == {
            "VWO": True,
            "BND": False,
        }

    def test_both_canaries_negative_goes_defensive(self):
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [-0.03], "BND": [-0.01], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=1)
        result = SignalLayer().compute(indicators, model)
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "defensive"
        )
        assert result.possession_winners is not None
        assert not result.possession_winners.loc[dates[0]].any()

    def test_threshold_2_requires_both_canaries_positive(self):
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.05], "BND": [-0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=2)
        result = SignalLayer().compute(indicators, model)
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "defensive"
        )
        assert result.possession_winners is not None
        assert not result.possession_winners.loc[dates[0]].any()

    def test_threshold_2_both_positive_goes_offensive(self):
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.05], "BND": [0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=2)
        result = SignalLayer().compute(indicators, model)
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "offensive"
        )
        assert result.possession_winners is not None
        assert result.possession_winners.loc[dates[0]].all()

    def test_zero_score_does_not_count_as_positive(self):
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.0], "BND": [0.0], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=1)
        result = SignalLayer().compute(indicators, model)
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "defensive"
        )
        assert result.possession_winners is not None
        assert not result.possession_winners.loc[dates[0]].any()

    def test_nan_canary_not_counted_as_positive(self):
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [float("nan")], "BND": [0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=2)
        result = SignalLayer().compute(indicators, model)
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "defensive"
        )

    def test_rf_ticker_not_used_in_breadth_comparison(self):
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
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "offensive"
        )

    def test_absolute_mode_unchanged(self):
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
        assert (
            result.by_universe["possession"].loc[dates[0], "next_possession"]
            == "offensive"
        )

    def test_multi_period_breadth_alternates(self):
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
        assert poss.iloc[0] == "offensive"  # VWO positive
        assert poss.iloc[1] == "defensive"  # both negative
        assert poss.iloc[2] == "offensive"  # both positive

    def test_breadth_all_nan_live_row_is_nan_and_warns(self, caplog):
        """BREADTH all-NaN row on/after start_date → NaN + WARNING."""
        import logging

        dates = _ME_DATES[:1]
        scores = _make_scores_df({"VWO": [np.nan], "BND": [np.nan]}, dates=dates)
        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            result, winners = _possession_breadth_comparison(
                scores, threshold=1, index=dates, start_date=date(1900, 1, 1)
            )
        assert pd.isna(result.iloc[0])
        assert not winners.loc[dates[0]].any()
        assert "no signal produced" in caplog.text

    def test_breadth_missing_canary_raises(self):
        """BREADTH canary absent from IndicatorData → its own ValueError."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.05], "CASH": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "GONE"], threshold=1)
        with pytest.raises(ValueError, match="BREADTH.*missing|missing.*GONE"):
            _compute_possession_signal(indicators, model)

    def test_breadth_derived_possession_uses_offensive_tickers(self):
        """Empty possession_tickers + BREADTH → offensive tickers are the
        canaries (the ADM-ETF configuration)."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"SPY": [0.05], "SCZ": [-0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.05], "SCZ": [-0.02]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = _make_model(
            possession_tickers=[],  # derived
            offensive_tickers=["SPY", "SCZ"],
            defensive_tickers=["BIL"],
            rf_ticker="CASH",
            possession_mode="BREADTH",
            possession_breadth_threshold=1,
        )
        result, _ = _compute_possession_signal(indicators, model)
        assert result["next_possession"].iloc[0] == "offensive"  # SPY > 0

        model2 = _make_model(
            possession_tickers=[],
            offensive_tickers=["SPY", "SCZ"],
            defensive_tickers=["BIL"],
            rf_ticker="CASH",
            possession_mode="BREADTH",
            possession_breadth_threshold=2,
        )
        result2, _ = _compute_possession_signal(indicators, model2)
        assert result2["next_possession"].iloc[0] == "defensive"  # only 1 of 2 positive


# ===========================================================================
# TestWarmupLogging — NaN rows before start_date are DEBUG, not WARNING
# ===========================================================================


class TestWarmupLogging:
    """The warmup-vs-live split: all-NaN rows BEFORE model.start_date are
    expected (DEBUG); only rows on/after start_date warrant a WARNING."""

    _FUTURE_START = date(2021, 1, 1)  # after every _ME_DATES entry (2020)

    def test_possession_warmup_nan_does_not_warn(self, caplog):
        import logging

        dates = _ME_DATES[:2]
        scores = _make_scores_df(
            {"SPY": [np.nan, np.nan], "CASHX": [np.nan, np.nan]}, dates=dates
        )
        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            result, _ = _possession_comparison(
                scores[["SPY"]],
                scores[["CASHX"]],
                "PERF",
                dates,
                start_date=self._FUTURE_START,
            )
        assert result.isna().all()
        assert len(caplog.records) == 0, (
            "Warmup NaN rows must log at DEBUG, not WARNING"
        )

    def test_breadth_warmup_nan_does_not_warn(self, caplog):
        import logging

        dates = _ME_DATES[:1]
        scores = _make_scores_df({"VWO": [np.nan], "BND": [np.nan]}, dates=dates)
        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            result, _ = _possession_breadth_comparison(
                scores, threshold=1, index=dates, start_date=self._FUTURE_START
            )
        assert pd.isna(result.iloc[0])
        assert len(caplog.records) == 0

    def test_select_top_n_warmup_nan_does_not_warn(self, caplog):
        import logging

        dates = _ME_DATES[:1]
        scores = _make_scores_df({"A": [np.nan], "B": [np.nan]}, dates=dates)
        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            result = _select_top_n(
                scores, "PERF", 2, "offensive", start_date=self._FUTURE_START
            )
        assert result == [[None, None]]
        assert len(caplog.records) == 0


# ===========================================================================
# TestMissingTickerValidation
# ===========================================================================


class TestMissingTickerValidation:
    def test_absolute_missing_possession_asset_raises(self):
        """ABSOLUTE mode: a possession asset (not just rf) absent from
        IndicatorData raises with the asset named."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"SPY": [0.1], "CASHX": [0.02]},
            dates=dates,
        )
        model = _make_model(
            possession_tickers=["GONE"],
            rf_ticker="CASHX",
        )
        with pytest.raises(ValueError, match="GONE"):
            _compute_possession_signal(indicators, model)


# ===========================================================================
# TestGapWarningSummarization — deep-history data gaps are summarized into a
# single warning (count + date range), not enumerated one line per gap date
# (issue #77).
# ===========================================================================


class TestGapWarningSummarization:
    def test_possession_all_nan_rows_summarized(self, caplog):
        """Many all-NaN live rows produce ONE summary warning with a count and
        a date range, not a dumped list of Timestamps."""
        import logging

        dates = _ME_DATES[:4]
        scores = _make_scores_df(
            {"SPY": [np.nan] * 4, "CASHX": [np.nan] * 4}, dates=dates
        )
        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            _possession_comparison(scores[["SPY"]], scores[["CASHX"]], "PERF", dates)

        warns = [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert len(warns) == 1
        msg = warns[0].getMessage()
        assert "4 live-period" in msg and " to " in msg
        assert "Timestamp(" not in msg  # not the old full-list dump

    def test_select_top_n_all_nan_rows_summarized(self, caplog):
        """_select_top_n emits ONE summary warning for N gap rows, not one per
        row (the per-date loop warning was the main flood source)."""
        import logging

        dates = _ME_DATES[:3]
        scores = _make_scores_df(
            {"SPY": [np.nan] * 3, "EFA": [np.nan] * 3}, dates=dates
        )
        with caplog.at_level(logging.WARNING, logger="tassall.signals"):
            _select_top_n(scores, "PERF", 1, "offensive")

        warns = [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert len(warns) == 1
        msg = warns[0].getMessage()
        assert "3 live-period" in msg and " to " in msg


@pytest.mark.parametrize(("weighting", "first"), [("PERF", "B"), ("RANK", "A")])
def test_full_offensive_ranking_preserves_slots_and_logs_once(weighting, first, caplog):
    model = _make_model(num_assets=3, lbp_weighting=weighting)
    ind = _make_indicator_data(
        offensive_scores={"A": [1.0, np.nan, 1.0], "B": [2.0, np.nan, np.nan]},
        dates=_ME_DATES[:3],
    )
    off = ind.by_universe["offensive"]
    plain = SignalLayer().compute(ind, model)
    assert plain.offensive_ranking is None and plain.offensive_period_returns is None
    model.period_loss_threshold = 10
    with pytest.raises(ValueError, match="period_return"):
        SignalLayer().compute(ind, model)
    returns = off.rename(columns={"lbp_score": "period_return"}, level="indicator")
    ind.by_universe["offensive"] = pd.concat([off, returns], axis=1)
    caplog.clear()
    signals = SignalLayer().compute(ind, model)
    for role in plain.by_universe:
        pd.testing.assert_frame_equal(
            signals.by_universe[role], plain.by_universe[role]
        )
    assert signals.offensive_ranking.shape == (3, 2)
    assert signals.offensive_ranking.iloc[0, 0] == first
    assert signals.offensive_ranking.iloc[1].isna().all()
    assert signals.offensive_ranking.iloc[2, 0] == "A"
    assert pd.isna(signals.offensive_ranking.iloc[2, 1])
    assert sum("offensive signal:" in record.message for record in caplog.records) == 1
    pd.testing.assert_frame_equal(
        signals.offensive_period_returns, returns.xs("period_return", axis=1, level=1)
    )
