"""
tests/indicators/test_indicators.py

Unit tests for tassall.indicators.indicators.IndicatorLayer.

These tests cover the orchestration logic in IndicatorLayer.compute():
  - Correct IndicatorData structure returned
  - MultiIndex column format (ticker, indicator_name)
  - All three universes populated
  - Availability mask applied correctly
  - source_frequency resolved correctly from source_frequencies
  - trading_frequency carried through to IndicatorData

Tests that verify the LBP scores themselves live in test_lbp.py.
These tests treat lbp scores as opaque and focus on structure.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    IndicatorData,
    LbpConfig,
    Model,
    PriceData,
    TaaConfig,
    TickerConfig,
    Universe,
)
from tassall.indicators.indicators import IndicatorLayer

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_monthly_price_data(
    tickers: list[str],
    n_months: int = 36,
    start: str = "2015-01-31",
    source_frequencies: dict[str, str] | None = None,
) -> PriceData:
    idx = pd.date_range(start, periods=n_months, freq="ME")
    prices = pd.DataFrame(
        {
            t: [100.0 + i + j * 10 for i in range(n_months)]
            for j, t in enumerate(tickers)
        },
        index=idx,
    )
    availability = pd.DataFrame(True, index=idx, columns=tickers)
    sf = source_frequencies or {t: "ME" for t in tickers}
    return PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=availability,
        date_range=(
            date(2015, 1, 31),
            date(2015, 1, 31) + pd.DateOffset(months=n_months),
        ),
        tickers=tickers,
        source_frequencies=sf,
    )


def make_daily_price_data(
    tickers: list[str],
    n_days: int = 600,
    start: str = "2015-01-02",
    source_frequencies: dict[str, str] | None = None,
) -> PriceData:
    idx = pd.date_range(start, periods=n_days, freq="B")
    prices = pd.DataFrame(
        {
            t: [100.0 + i * 0.5 + j * 50 for i in range(n_days)]
            for j, t in enumerate(tickers)
        },
        index=idx,
    )
    availability = pd.DataFrame(True, index=idx, columns=tickers)
    sf = source_frequencies or {t: "D" for t in tickers}
    return PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=availability,
        date_range=(date(2015, 1, 2), date(2015, 1, 2) + pd.DateOffset(days=n_days)),
        tickers=tickers,
        source_frequencies=sf,
    )


def make_model(
    offensive: list[str] | None = None,
    defensive: list[str] | None = None,
    possession: list[str] | None = None,
    risk_free: str = "CASH",
    lbp_lengths: list[int] | None = None,
    lbp_units: list[str] | None = None,
    lbp_weights: list[int] | None = None,
    lbp_weighting: str = "PERF",
    trading_frequency: str = "ME",
) -> Model:
    def tcs(tickers):
        return [TickerConfig(ticker=t, source="YF") for t in tickers]

    lengths = lbp_lengths or [12]
    units = lbp_units or ["M"]
    weights = lbp_weights or [100]
    lbp_cfg = LbpConfig(
        lengths=lengths, units=units, weights=weights, weighting=lbp_weighting
    )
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
        taa_config=TaaConfig(default_lbp=lbp_cfg),
        warmup_days=max(
            (length + 1) * (31 if unit == "M" else 2)
            for length, unit in zip(lengths, units, strict=True)
        ),
    )


# ---------------------------------------------------------------------------
# TestIndicatorDataStructure
# ---------------------------------------------------------------------------


class TestIndicatorDataStructure:
    def test_returns_indicator_data_instance(self):
        """compute() must return an IndicatorData."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        assert isinstance(result, IndicatorData)

    def test_by_universe_has_all_three_keys(self):
        """by_universe must contain all three Universe enum value strings."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        assert set(result.by_universe.keys()) == {
            Universe.POSSESSION.value,
            Universe.OFFENSIVE.value,
            Universe.DEFENSIVE.value,
        }

    def test_trading_frequency_carried_through(self):
        """IndicatorData.trading_frequency must match model.trading_frequency."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(trading_frequency="ME")
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        assert result.trading_frequency == "ME"


# ---------------------------------------------------------------------------
# TestMultiIndexColumns
# ---------------------------------------------------------------------------


class TestMultiIndexColumns:
    def test_columns_are_multiindex(self):
        """Each by_universe DataFrame must have a MultiIndex on columns."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        for key, df in result.by_universe.items():
            if df.empty:
                continue
            assert isinstance(df.columns, pd.MultiIndex), (
                f"by_universe['{key}'] columns are not a MultiIndex"
            )

    def test_multiindex_levels_are_ticker_then_indicator(self):
        """Column MultiIndex level names must be ['ticker', 'indicator']."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        off_df = result.by_universe[Universe.OFFENSIVE.value]
        assert list(off_df.columns.names) == ["ticker", "indicator"]

    def test_offensive_has_lbp_score_columns_for_each_ticker(self):
        """Offensive universe df: each ticker has an lbp_score column."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        off_df = result.by_universe[Universe.OFFENSIVE.value]
        lbp_scores = off_df.xs("lbp_score", axis=1, level="indicator")
        assert set(lbp_scores.columns) == {"SPY", "EFA"}

    def test_possession_has_risk_free_lbp_score(self):
        """Possession universe df: risk_free ticker has an lbp_score column."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        poss_df = result.by_universe[Universe.POSSESSION.value]
        lbp_scores = poss_df.xs("lbp_score", axis=1, level="indicator")
        assert "CASH" in lbp_scores.columns

    def test_defensive_has_only_defensive_tickers(self):
        """Defensive universe df: only defensive tickers present."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        def_df = result.by_universe[Universe.DEFENSIVE.value]
        lbp_scores = def_df.xs("lbp_score", axis=1, level="indicator")
        assert set(lbp_scores.columns) == {"IEF"}


# ---------------------------------------------------------------------------
# TestAvailabilityMask
# ---------------------------------------------------------------------------


class TestAvailabilityMask:
    def test_unavailable_ticker_dates_are_nan(self):
        """
        If a ticker is unavailable on certain dates (availability=False),
        the lbp_score for that ticker on those dates must be NaN.
        """
        tickers = ["SPY", "EFA", "CASH"]
        n_months = 36
        idx = pd.date_range("2015-01-31", periods=n_months, freq="ME")
        prices_df = pd.DataFrame(
            {
                "SPY": [100 + i * 2 for i in range(n_months)],
                "EFA": [100 + i * 1 for i in range(n_months)],
                "CASH": [100 + i * 0.1 for i in range(n_months)],
            },
            index=idx,
        )
        # Mark EFA as unavailable for the first 15 months
        availability = pd.DataFrame(True, index=idx, columns=tickers)
        availability.loc[idx[:15], "EFA"] = False

        price_data = PriceData(
            prices=prices_df,
            returns=prices_df.pct_change(),
            availability=availability,
            date_range=(date(2015, 1, 31), date(2017, 12, 31)),
            tickers=tickers,
            source_frequencies={t: "ME" for t in tickers},
        )
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
        )
        layer = IndicatorLayer()
        result = layer.compute(price_data, model)
        off_df = result.by_universe[Universe.OFFENSIVE.value]
        efa_scores = off_df[("EFA", "lbp_score")]

        # After warmup (first 12), the unavailability window extends to row 14
        # All of rows 12–14 should be NaN for EFA due to availability mask
        unavailable_rows = efa_scores.loc[idx[12:15]]
        assert unavailable_rows.isna().all(), (
            f"Expected NaN for unavailable EFA dates, got:\n{unavailable_rows}"
        )

    def test_available_ticker_dates_are_not_nan(self):
        """Tickers with no availability restriction have non-NaN scores after warmup."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_price_data(tickers, n_months=36)
        model = make_model(
            offensive=["SPY", "EFA"],
            defensive=["SPY"],  # reuse SPY so defensive has a ticker present in prices
            risk_free="CASH",
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        off_df = result.by_universe[Universe.OFFENSIVE.value]
        spy_scores = off_df[("SPY", "lbp_score")]
        valid = spy_scores.iloc[12:]  # skip warmup
        assert valid.notna().all()

    def test_ticker_absent_from_availability_left_untouched(self):
        """A scored ticker with no availability column is not masked —
        documented behavior for e.g. risk_free outside the mask scope."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_price_data(tickers, n_months=36)
        # Drop CASH from the availability frame entirely
        prices.availability.drop(columns=["CASH"], inplace=True)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["SPY"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        poss_df = result.by_universe[Universe.POSSESSION.value]
        cash_scores = poss_df[("CASH", "lbp_score")]
        assert cash_scores.iloc[12:].notna().all(), (
            "CASH has no availability column — its scores must not be masked"
        )

    def test_daily_availability_masks_monthly_scores(self):
        """Daily availability reindexed (ffill) onto the trading-frequency
        score index: a month whose month-end falls in an unavailable window
        must have a NaN score."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_daily_price_data(tickers, n_days=600)
        # EFA unavailable for all of June 2016
        mask_window = (prices.availability.index >= "2016-06-01") & (
            prices.availability.index <= "2016-06-30"
        )
        prices.availability.loc[mask_window, "EFA"] = False
        model = make_model(
            offensive=["SPY", "EFA"],
            defensive=["SPY"],
            risk_free="CASH",
            trading_frequency="ME",
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        off_df = result.by_universe[Universe.OFFENSIVE.value]
        efa = off_df[("EFA", "lbp_score")]
        june_end = pd.Timestamp("2016-06-30")
        assert june_end in efa.index
        assert pd.isna(efa.loc[june_end]), (
            "June 2016 month-end score must be masked (EFA unavailable all June)"
        )

    def test_scores_before_availability_window_are_masked(self):
        """Score dates preceding the availability frame's start are masked
        via fillna(False) — no availability data means not available."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_price_data(tickers, n_months=36)
        # Truncate availability: first 18 months have no availability rows
        prices.availability.drop(prices.availability.index[:18], inplace=True)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["SPY"], risk_free="CASH"
        )
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        off_df = result.by_universe[Universe.OFFENSIVE.value]
        spy = off_df[("SPY", "lbp_score")]
        # Rows 12-17 are post-warmup but pre-availability-window → masked
        assert spy.iloc[12:18].isna().all()
        assert spy.iloc[18:].notna().all()


# ---------------------------------------------------------------------------
# TestIndicatorSelection — unknown / empty indicator lists
# ---------------------------------------------------------------------------


class TestIndicatorSelection:
    def test_unknown_indicator_alongside_lbp_raises(self):
        """LBP frames + an unrecognised indicator name → ValueError from
        _indicator_names_for (frame/name count mismatch is impossible to
        reach silently)."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        model.indicators = ["LBP", "MACD"]
        layer = IndicatorLayer()
        with pytest.raises(ValueError, match="Unknown indicator"):
            layer.compute(prices, model)

    def test_unknown_indicator_alone_yields_empty_frames(self):
        """An unrecognised indicator with no LBP produces empty universe
        frames (documented current behavior: unknown names are only
        validated when frames exist to pair with them)."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        model.indicators = ["MACD"]
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        for df in result.by_universe.values():
            assert df.empty

    def test_empty_indicator_list_yields_empty_frames(self):
        """indicators=[] → all three universes carry empty DataFrames.
        (ModelStore blocks this for TAA configs at parse time; direct Model
        construction can still reach it.)"""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_price_data(tickers)
        model = make_model(
            offensive=["SPY", "EFA"], defensive=["IEF"], risk_free="CASH"
        )
        model.indicators = []
        layer = IndicatorLayer()
        result = layer.compute(prices, model)
        assert set(result.by_universe.keys()) == {
            Universe.POSSESSION.value,
            Universe.OFFENSIVE.value,
            Universe.DEFENSIVE.value,
        }
        for df in result.by_universe.values():
            assert df.empty


# ---------------------------------------------------------------------------
# TestNativeFrequencyResolution
# ---------------------------------------------------------------------------


class TestNativeFrequencyResolution:
    def test_all_ME_sources_resolves_to_ME(self):
        """All source_frequencies = ME → _resolve_source_frequency returns 'ME'."""
        from tassall.indicators.indicators import IndicatorLayer

        tickers = ["SPY", "CASH"]
        prices = make_monthly_price_data(
            tickers, source_frequencies={"SPY": "ME", "CASH": "ME"}
        )
        result = IndicatorLayer._resolve_source_frequency(prices)
        assert result == "ME"

    def test_any_D_source_resolves_to_D(self):
        """Any source_frequency = D → _resolve_source_frequency returns 'D'."""
        tickers = ["SPY", "CASH"]
        prices = make_monthly_price_data(
            tickers, source_frequencies={"SPY": "D", "CASH": "ME"}
        )
        result = IndicatorLayer._resolve_source_frequency(prices)
        assert result == "D"

    def test_all_D_sources_resolves_to_D(self):
        """All source_frequencies = D → _resolve_source_frequency returns 'D'."""
        tickers = ["SPY", "CASH"]
        prices = make_daily_price_data(
            tickers, source_frequencies={"SPY": "D", "CASH": "D"}
        )
        result = IndicatorLayer._resolve_source_frequency(prices)
        assert result == "D"

    def test_empty_source_frequencies_resolves_to_D(self):
        """Empty source_frequencies → defaults to 'D' (safe fallback)."""
        tickers = ["SPY"]
        prices = make_daily_price_data(tickers, source_frequencies={})
        result = IndicatorLayer._resolve_source_frequency(prices)
        assert result == "D"


@pytest.mark.parametrize(
    ("cadence", "unit"), [("W-FRI", "M"), ("D", "M"), ("B", "M"), ("ME", "D")]
)
def test_screen_preserves_score_grid_with_foreign_terminal_rows(cadence, unit):
    prices = make_daily_price_data(
        ["SPY", "EFA", "IEF", "CASH"], start="2024-05-01", n_days=44
    )
    calendar = prices.prices.index[prices.prices.index <= "2024-06-28"]
    prices.trading_calendar = calendar
    outer = calendar.union(pd.to_datetime(["2024-06-29", "2024-07-01"]))
    prices.prices = prices.prices.reindex(outer).ffill()
    prices.availability = prices.availability.reindex(outer).ffill()
    model = make_model(lbp_lengths=[1], lbp_units=[unit], trading_frequency=cadence)
    old = IndicatorLayer().compute(prices, model).by_universe
    model.period_loss_threshold = 10
    screened = IndicatorLayer().compute(prices, model).by_universe
    for role in ["defensive", "possession"]:
        pd.testing.assert_frame_equal(screened[role], old[role])
    pd.testing.assert_frame_equal(
        screened["offensive"].xs("lbp_score", axis=1, level=1),
        old["offensive"].xs("lbp_score", axis=1, level=1),
    )
    if cadence == "ME":
        assert pd.Timestamp("2024-07-31") not in screened["offensive"].index
    else:
        # The extra score-grid label has no trading period of its own, so it
        # repeats the last real period's return, as its scores do.
        returns = screened["offensive"][("SPY", "period_return")]
        assert np.isfinite(returns.iloc[-1])
        assert np.allclose(returns.iloc[-1], returns.loc["2024-06-28"])


def test_screen_one_month_matches_clean_single_term_scores():
    model = make_model(lbp_lengths=[1], lbp_units=["M"])
    model.period_loss_threshold = 10
    prices = make_daily_price_data(["SPY", "EFA", "IEF", "CASH"])
    frame = IndicatorLayer().compute(prices, model).by_universe["offensive"]
    assert np.allclose(
        frame.xs("period_return", axis=1, level=1),
        frame.xs("lbp_score", axis=1, level=1),
        equal_nan=True,
    )


@pytest.mark.parametrize("cadence", ["D", "B"])
def test_first_postholiday_return_uses_friday(cadence):
    model = make_model(lbp_lengths=[1], lbp_units=["D"], trading_frequency=cadence)
    model.period_loss_threshold = 10
    prices = make_daily_price_data(
        ["SPY", "EFA", "IEF", "CASH"], start="2024-05-23", n_days=5
    )
    prices.trading_calendar = prices.prices.index.drop(pd.Timestamp("2024-05-27"))
    frame = IndicatorLayer().compute(prices, model).by_universe["offensive"]
    returns = frame[("SPY", "period_return")]
    assert np.allclose(returns.loc["2024-05-24"], 100.5 / 100 - 1)
    # The holiday label is not a trading period: it repeats Friday's return.
    assert np.allclose(returns.loc["2024-05-27"], returns.loc["2024-05-24"])
    assert np.allclose(returns.loc["2024-05-28"], 101.5 / 100.5 - 1)


def test_prior_nonmember_price_counts_on_first_eligible_period():
    prices = make_monthly_price_data(["SPY", "EFA", "IEF", "CASH"], n_months=3)
    model = make_model(lbp_lengths=[1])
    model.period_loss_threshold = 10
    model.offensive_tickers[0].membership = ((date(2015, 2, 1), None),)
    prices.availability.loc["2015-01-31", "SPY"] = False
    frame = IndicatorLayer().compute(prices, model).by_universe["offensive"]
    assert np.allclose(frame.loc["2015-02-28", ("SPY", "period_return")], 0.01)


def test_friday_return_is_stable_through_indicator_with_weekend_data():
    model = make_model(lbp_lengths=[1], lbp_units=["D"], trading_frequency="B")
    model.period_loss_threshold = 10
    prices = make_daily_price_data(
        ["SPY", "EFA", "IEF", "CASH"], start="2024-06-26", n_days=3
    )
    layer = IndicatorLayer()
    friday = pd.Timestamp("2024-06-28")
    col = ("SPY", "period_return")
    before = layer.compute(prices, model).by_universe["offensive"].at[friday, col]
    prices.prices.loc[pd.Timestamp("2024-06-30")] = prices.prices.loc[friday] * 0.75
    prices.availability.loc[pd.Timestamp("2024-06-30")] = True
    prices.trading_calendar = prices.prices.index
    after = layer.compute(prices, model).by_universe["offensive"].at[friday, col]
    assert np.allclose(before, after)


@pytest.mark.parametrize("start_date", [date(2024, 5, 1), date(2024, 5, 31)])
def test_monthly_floor_supplies_return_for_first_live_allocation(start_date):
    from tassall.model_store.model_store import period_loss_warmup_days

    model = make_model(lbp_lengths=[20], lbp_units=["D"], trading_frequency="ME")
    model.period_loss_threshold = 10
    model.start_date = start_date
    start = pd.Timestamp(model.start_date) - pd.Timedelta(
        days=period_loss_warmup_days(model)
    )
    prices = make_daily_price_data(
        ["SPY", "EFA", "IEF", "CASH"], start=start, n_days=70
    )
    frame = IndicatorLayer().compute(prices, model).by_universe["offensive"]
    anchor = frame.index[frame.index < pd.Timestamp(model.start_date)][-1]
    assert anchor == pd.Timestamp("2024-04-30")
    assert np.isfinite(frame.loc[anchor, ("SPY", "period_return")])
