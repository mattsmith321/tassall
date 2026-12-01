"""
tests/market_data/test_market_data.py

Unit tests for tassall.market_data.market_data.MarketData.

MarketData orchestrates fetching, windowing, availability masking, and
PriceData assembly. Tests use a stub Fetcher that returns synthetic data
— no network calls, no disk I/O.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import replace
from datetime import date, datetime, timedelta
from itertools import combinations
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from pandas.tseries.holiday import USFederalHolidayCalendar
from pandas.tseries.offsets import CustomBusinessDay

from tassall.allocation.allocation import AllocationLayer
from tassall.analytics.analytics import (
    AnalyticsLayer,
    _calendar_window,
    _classify_inflation_coverage,
    _compute_metrics,
    _compute_monthly_inflation,
    _get_periods_per_year,
)
from tassall.contracts import (
    LbpConfig,
    Model,
    PortfolioConfig,
    PriceData,
    RunContext,
    TaaConfig,
    TickerConfig,
)
from tassall.decisions.decisions import DecisionLayer
from tassall.indicators.indicators import IndicatorLayer
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.market_data import (
    MarketData,
    TradingCalendarError,
    _build_trading_calendar,
    _chain_is_off_calendar,
    _composite_coverage_rows,
    _pricedata_key,
)
from tassall.market_data.sources.base_source import BaseSource
from tassall.market_data.sources.csv_source import CsvSource
from tassall.presentation.excel import ExcelPresenter
from tassall.signals.signals import SignalLayer
from tassall.simulation.simulation import SimulationLayer
from tassall.strategies.dual_momentum import ExtendedDualMomentum
from tests.conftest import make_daily_prices

# ---------------------------------------------------------------------------
# Stub Fetcher
# ---------------------------------------------------------------------------


def make_stub_fetcher(price_map: dict[str, pd.DataFrame]) -> Fetcher:
    """
    Return a Fetcher mock whose fetch() returns the DataFrame from price_map
    keyed by TickerConfig.ticker.
    """

    def fetch(config: TickerConfig) -> pd.DataFrame:
        if config.ticker == "CPIAUCSL" and config.ticker not in price_map:
            raise FileNotFoundError("synthetic CPI fixture omitted")
        return price_map[config.ticker]

    fetcher = MagicMock(spec=Fetcher)
    fetcher.fetch.side_effect = fetch
    return fetcher


def default_price_map() -> dict[str, pd.DataFrame]:
    """
    Provide a default set of synthetic price series covering a wide date range
    so that windowing tests have data to cut into.
    """
    tickers = ["SPY", "IEF", "BIL", "TB3MS", "CPIAUCSL"]
    return {
        t: make_daily_prices(t, "2010-01-04", "2024-12-31", start_price=100.0)
        for t in tickers
    }


def make_market_data(
    price_map: dict[str, pd.DataFrame], registry: dict | None = None
) -> MarketData:
    """Build a MarketData instance with a stub fetcher and optional registry."""
    fetcher = make_stub_fetcher(price_map)
    return MarketData(fetcher=fetcher, registry=registry or {})


class TestCompositeAssembly:
    @staticmethod
    def _model(*, open_run: bool = False) -> Model:
        return Model(
            name="BLEND",
            description="blend",
            strategy="PORTFOLIO",
            trading_frequency="ME",
            start_date=date(2020, 1, 1),
            end_date=date(2020, 3, 15),
            open_run=open_run,
            tickers=[
                TickerConfig("Sleeve", source="MODEL"),
                TickerConfig("CORE", source="CSV"),
            ],
            portfolio_config=PortfolioConfig(
                weights=[50, 50], rebalance_frequency="ME"
            ),
            risk_free_ticker=TickerConfig("RF", source="CSV"),
            benchmark_ticker=TickerConfig("BM", source="CSV"),
            inflation_ticker=TickerConfig("CPI", source="CSV"),
        )

    @staticmethod
    def _synthetic() -> tuple[pd.Series, pd.DatetimeIndex]:
        live = pd.DatetimeIndex(["2020-01-31", "2020-02-29", "2020-03-31"])
        index = pd.DatetimeIndex(["2019-12-31", *live])
        return pd.Series([1.0, 1.1, 1.2, 1.3], index=index), live

    def test_partial_terminal_is_clamped_and_return_preserved(self) -> None:
        real = {
            ticker: make_daily_prices(ticker, "2019-12-01", "2020-02-14")
            for ticker in ("CORE", "RF", "BM", "CPI")
        }
        market_data = make_market_data(real)
        series, live = self._synthetic()

        result = market_data.fetch_composite(
            self._model(),
            {"Sleeve": series},
            {"Sleeve": "ME"},
            {"Sleeve": live},
        )

        end = pd.Timestamp("2020-03-15")
        assert result.prices.index.max() == end
        assert np.isclose(result.prices.loc[end, "Sleeve"], 1.3)
        monthly = result.prices["Sleeve"].resample("ME").last().pct_change()
        assert np.isclose(monthly.loc["2020-03-31"], 1.3 / 1.2 - 1.0)
        assert result.availability.loc[end, "Sleeve"]
        assert not result.availability.loc[pd.Timestamp("2019-12-31"), "Sleeve"]
        assert end not in result.trading_calendar
        assert result.trading_calendar.equals(
            result.trading_calendar.unique().sort_values()
        )
        assert result.returns.equals(result.prices.pct_change())
        assert result.date_range == (
            result.prices.index.min().date(),
            result.prices.index.max().date(),
        )
        assert any(gap.ticker == "CORE" for gap in result.coverage_gaps)

    def test_source_tickers_extend_with_synthetic_labels(self) -> None:
        # A real constituent WITH a backfill chain makes source_tickers
        # non-None; the synthetic column must then carry its section label on
        # live rows as an object column (#265: reindex materialized it as
        # float64 and the label assignment raised TypeError).
        real = {
            ticker: make_daily_prices(ticker, "2019-12-01", "2020-03-31")
            for ticker in ("RF", "BM", "CPI")
        }
        real["CORE"] = _make_spliced_price_df(
            canonical="CORE",
            backfill="OLD-CORE",
            splice_date="2020-02-01",
            start="2019-12-02",
            end="2020-03-31",
        )
        market_data = make_market_data(real)
        series, live = self._synthetic()

        result = market_data.fetch_composite(
            self._model(),
            {"Sleeve": series},
            {"Sleeve": "ME"},
            {"Sleeve": live},
        )

        provenance = result.source_tickers
        assert provenance is not None
        assert provenance.index.equals(result.prices.index)
        assert list(provenance.columns) == list(result.prices.columns)
        sleeve = provenance["Sleeve"]
        assert sleeve.loc[pd.Timestamp("2020-01-31")] == "Sleeve"
        # Terminal live observation is clamped onto end_date and stays labeled.
        assert sleeve.loc[pd.Timestamp("2020-03-15")] == "Sleeve"
        # The anchor row is a calculation-only price, never labeled provenance.
        assert pd.isna(sleeve.loc[pd.Timestamp("2019-12-31")])
        core_early = provenance["CORE"].loc[: pd.Timestamp("2020-01-31")].dropna()
        assert (core_early == "OLD-CORE").all()

    def test_signal_close_is_required(self) -> None:
        model = replace(self._model(), trade_execution="next_close")
        series, live = self._synthetic()

        with pytest.raises(ValueError, match="signal_close"):
            make_market_data({}).fetch_composite(
                model,
                {"Sleeve": series},
                {"Sleeve": "ME"},
                {"Sleeve": live},
            )

    @pytest.mark.parametrize(
        "real_end, expects_core_gap", [("2020-02-14", True), ("2020-03-15", False)]
    )
    def test_open_coverage_uses_combined_frontier(
        self,
        real_end: str,
        expects_core_gap: bool,
    ) -> None:
        real = {
            ticker: make_daily_prices(ticker, "2019-12-01", real_end)
            for ticker in ("CORE", "RF", "BM", "CPI")
        }
        series, live = self._synthetic()

        result = make_market_data(real).fetch_composite(
            self._model(open_run=True),
            {"Sleeve": series},
            {"Sleeve": "ME"},
            {"Sleeve": live},
        )

        core_gaps = [gap for gap in result.coverage_gaps if gap.ticker == "CORE"]
        assert bool(core_gaps) is expects_core_gap

    def test_taa_composite_preserves_real_universe_trailing_gap(self) -> None:
        model = Model(
            name="TAA-BENCHMARK",
            description="taa with model benchmark",
            strategy="XDM",
            trading_frequency="ME",
            start_date=date(2020, 1, 1),
            end_date=date(2020, 3, 15),
            offensive_tickers=[TickerConfig("STALE", source="CSV")],
            defensive_tickers=[TickerConfig("LIVE", source="CSV")],
            risk_free_ticker=TickerConfig("RF", source="CSV"),
            benchmark_ticker=TickerConfig("BENCH", source="MODEL"),
            inflation_ticker=TickerConfig("CPI", source="CSV"),
            indicators=["LBP"],
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
            ),
        )
        real = {
            "STALE": make_daily_prices("STALE", "2019-11-01", "2020-02-14"),
            **{
                ticker: make_daily_prices(ticker, "2019-11-01", "2020-03-13")
                for ticker in ("LIVE", "RF", "CPI")
            },
        }
        series, live = self._synthetic()

        result = make_market_data(real).fetch_composite(
            model,
            {"BENCH": series},
            {"BENCH": "ME"},
            {"BENCH": live},
        )

        assert [gap.ticker for gap in result.coverage_gaps] == ["STALE"]
        assert result.coverage_gaps[0].membership_explained is False

    def test_benchmark_only_column_does_not_define_open_frontier(self) -> None:
        model = Model(
            name="ASSET-BENCHMARK",
            description="asset with model benchmark",
            strategy="ASSET",
            trading_frequency="ME",
            start_date=date(2020, 1, 1),
            end_date=date(2020, 3, 15),
            open_run=True,
            tickers=[TickerConfig("CORE", source="CSV")],
            risk_free_ticker=TickerConfig("RF", source="CSV"),
            benchmark_ticker=TickerConfig("BENCH", source="MODEL"),
            inflation_ticker=TickerConfig("CPI", source="CSV"),
        )
        real = {
            ticker: make_daily_prices(ticker, "2019-12-01", "2020-02-14")
            for ticker in ("CORE", "RF", "CPI")
        }
        series, live = self._synthetic()

        result = make_market_data(real).fetch_composite(
            model,
            {"BENCH": series},
            {"BENCH": "ME"},
            {"BENCH": live},
        )

        assert result.coverage_gaps == []

    def test_coincident_benchmark_is_checked_once_via_traded_role(self) -> None:
        model = replace(
            self._model(),
            benchmark_ticker=TickerConfig("Sleeve", source="MODEL"),
            possession_tickers=[TickerConfig("Sleeve", source="MODEL")],
        )
        index = pd.DatetimeIndex(["2020-01-31", "2020-02-29", "2020-03-15"])
        availability = pd.DataFrame(
            {"Sleeve": True, "CORE": True},
            index=index,
        )

        rows = _composite_coverage_rows(model, availability, {})

        assert [row[0] for row in rows] == ["Sleeve", "CORE"]

    def test_composite_coverage_skips_absent_checked_column(self) -> None:
        model = replace(
            self._model(),
            offensive_tickers=[TickerConfig("ABSENT", source="CSV")],
        )
        index = pd.DatetimeIndex(["2020-01-31", "2020-02-29", "2020-03-15"])
        availability = pd.DataFrame(
            {"Sleeve": True, "CORE": True},
            index=index,
        )

        rows = _composite_coverage_rows(model, availability, {})

        assert [row[0] for row in rows] == ["Sleeve", "CORE"]


# ---------------------------------------------------------------------------
# PriceData is returned with expected shape
# ---------------------------------------------------------------------------


class TestFetchReturnsValidPriceData:
    def test_info_narrative_and_debug_processing_levels(self, basic_model, caplog):
        market_data = make_market_data(default_price_map())

        with caplog.at_level(logging.DEBUG, logger="tassall.market_data.market_data"):
            market_data.fetch(basic_model)

        records = caplog.records
        fetching = next(r for r in records if "MarketData: fetching" in r.getMessage())
        windowing = next(
            r for r in records if "MarketData: windowing" in r.getMessage()
        )
        processing = [
            r for r in records if "MarketData: processing ticker" in r.getMessage()
        ]

        assert fetching.levelno == logging.INFO
        assert windowing.levelno == logging.INFO
        assert processing
        assert all(record.levelno == logging.DEBUG for record in processing)

    def test_returns_price_data_instance(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert isinstance(result, PriceData)

    def test_prices_is_dataframe(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert isinstance(result.prices, pd.DataFrame)

    def test_returns_is_dataframe(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert isinstance(result.returns, pd.DataFrame)

    def test_availability_is_boolean_dataframe(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert result.availability.dtypes.apply(pd.api.types.is_bool_dtype).all()

    def test_tickers_list_matches_columns(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert set(result.tickers) == set(result.prices.columns)


# ---------------------------------------------------------------------------
# Deduplication: same ticker in multiple universes fetched once
# ---------------------------------------------------------------------------


class TestDeduplication:
    def test_spy_in_offensive_and_benchmark_fetched_once(self, basic_model):
        """
        basic_model has SPY in offensive_tickers and as benchmark_ticker.
        Fetcher.fetch should be called only once for SPY.
        """
        fetcher = make_stub_fetcher(default_price_map())
        MarketData(fetcher=fetcher).fetch(basic_model)

        called_tickers = [c.args[0].ticker for c in fetcher.fetch.call_args_list]
        assert called_tickers.count("SPY") == 1

    def test_all_unique_tickers_are_fetched(self, basic_model):
        fetcher = make_stub_fetcher(default_price_map())
        MarketData(fetcher=fetcher).fetch(basic_model)

        called_tickers = set(c.args[0].ticker for c in fetcher.fetch.call_args_list)
        expected = {"SPY", "IEF", "BIL", "TB3MS", "CPIAUCSL"}
        assert called_tickers == expected


# ---------------------------------------------------------------------------
# Windowing: prices are sliced to [warmup_start, end_date]
# ---------------------------------------------------------------------------


class TestWindowing:
    def test_prices_do_not_extend_past_end_date(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert result.prices.index.max().date() <= basic_model.end_date

    def test_prices_start_before_model_start_date(self, basic_model):
        """Warmup window means prices should start before model.start_date."""
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert result.prices.index.min().date() < basic_model.start_date

    def test_date_range_tuple_matches_actual_data(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert result.date_range[0] == result.prices.index.min().date()
        assert result.date_range[1] == result.prices.index.max().date()


class TestExecutionSurfaces:
    def test_next_close_builds_exact_fixed_horizon(self, basic_model):
        market_data = make_market_data(default_price_map())
        model = replace(basic_model, trade_execution="next_close")

        with patch.object(
            market_data,
            "_build_price_matrix",
            wraps=market_data._build_price_matrix,
        ) as build:
            market_data.fetch(model)

        expected = basic_model.end_date + timedelta(days=10)
        assert build.call_args_list[1].args[3] == expected

    def test_tail_is_isolated_and_terminal_proof_uses_full_history(self, basic_model):
        market_data = make_market_data(default_price_map())
        legacy = market_data.fetch(basic_model)
        shifted = market_data.fetch(replace(basic_model, trade_execution="next_close"))

        assert shifted is not legacy
        assert shifted.prices.equals(legacy.prices)
        assert shifted.prices.index.max().date() <= basic_model.end_date
        assert shifted.execution_prices is not None
        horizon = pd.Timestamp(basic_model.end_date) + pd.Timedelta(days=10)
        assert shifted.execution_prices.index.max() <= horizon
        terminal = shifted.terminal_observations["SPY"]
        assert terminal is not None
        assert terminal > pd.Timestamp(basic_model.end_date)

    def test_signal_close_has_no_execution_surface(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)

        assert result.execution_prices is None
        assert result.native_observations == {}
        assert result.terminal_observations == {}

    def test_terminal_proof_respects_valid_to(self, basic_model):
        model = replace(
            basic_model,
            trade_execution="next_close",
            offensive_tickers=[
                replace(
                    basic_model.offensive_tickers[0],
                    valid_to=basic_model.end_date,
                ),
                *basic_model.offensive_tickers[1:],
            ],
        )
        result = make_market_data(default_price_map()).fetch(model)

        assert result.terminal_observations["SPY"] is None

    def test_native_provenance_excludes_nan_and_pre_valid_from_rows(self, basic_model):
        raw = default_price_map()
        nan_date = pd.Timestamp("2018-06-01")
        raw["SPY"].loc[nan_date, "adj_close"] = float("nan")
        valid_from = date(2016, 1, 1)
        model = replace(
            basic_model,
            trade_execution="next_close",
            offensive_tickers=[
                replace(basic_model.offensive_tickers[0], valid_from=valid_from),
                *basic_model.offensive_tickers[1:],
            ],
        )

        result = make_market_data(raw).fetch(model)
        native = result.native_observations["SPY"]

        assert native.index.min() >= pd.Timestamp(valid_from)
        assert nan_date not in native.index
        assert native.notna().all()


# ---------------------------------------------------------------------------
# Availability mask
# ---------------------------------------------------------------------------


class TestAvailabilityMask:
    def test_mask_shape_matches_prices(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert result.availability.shape == result.prices.shape

    def test_nan_prices_marked_unavailable(self, basic_model):
        """
        A ticker with NaN on specific dates should be False in availability
        on those dates.
        """
        prices = default_price_map()
        nan_date = "2016-06-01"
        prices["IEF"].loc[nan_date, "adj_close"] = float("nan")

        result = make_market_data(prices).fetch(basic_model)

        ief_avail = result.availability["IEF"]
        assert nan_date in ief_avail.index.strftime("%Y-%m-%d").tolist(), (
            "NaN injection date not present in windowed result"
        )
        assert not ief_avail.at[pd.Timestamp(nan_date)]

    def test_valid_from_masks_early_dates(self):
        """
        TickerConfig.valid_from should mark dates before it as unavailable.
        """
        model = Model(
            name="avail_test",
            description="",
            strategy="XDM",
            link=None,
            possession_tickers=[],
            offensive_tickers=[
                TickerConfig(ticker="SPY", source="YF", valid_from=date(2018, 1, 1)),
            ],
            defensive_tickers=[
                TickerConfig(ticker="BIL", source="YF"),
            ],
            trading_frequency="ME",
            num_assets=1,
            warmup_days=124,
            indicators=["LBP"],
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[3], units=["M"], weights=[100])
            ),
            start_date=date(2017, 1, 1),
            end_date=date(2020, 12, 31),
            start_balance=10_000.0,
            risk_free_ticker=TickerConfig(ticker="TB3MS", source="FRED"),
            benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
            source="YFinance",
        )

        prices = {
            t: make_daily_prices(t, "2014-01-02", "2021-12-31")
            for t in ["SPY", "BIL", "TB3MS"]
        }
        result = make_market_data(prices).fetch(model)

        spy_avail = result.availability["SPY"]
        before_valid_from = spy_avail[spy_avail.index < pd.Timestamp("2018-01-01")]
        assert not before_valid_from.any(), (
            "SPY should be unavailable before valid_from"
        )

    def test_valid_to_masks_late_dates(self):
        """
        TickerConfig.valid_to should mark dates after it as unavailable.
        """
        model = Model(
            name="avail_test_to",
            description="",
            strategy="XDM",
            link=None,
            possession_tickers=[],
            offensive_tickers=[
                TickerConfig(ticker="VFINX", source="YF", valid_to=date(2018, 12, 31)),
            ],
            defensive_tickers=[
                TickerConfig(ticker="BIL", source="YF"),
            ],
            trading_frequency="ME",
            num_assets=1,
            warmup_days=124,
            indicators=["LBP"],
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[3], units=["M"], weights=[100])
            ),
            start_date=date(2015, 1, 1),
            end_date=date(2020, 12, 31),
            start_balance=10_000.0,
            risk_free_ticker=TickerConfig(ticker="TB3MS", source="FRED"),
            benchmark_ticker=TickerConfig(ticker="VFINX", source="YF"),
            source="YFinance",
        )

        prices = {
            t: make_daily_prices(t, "2010-01-04", "2021-12-31")
            for t in ["VFINX", "BIL", "TB3MS"]
        }
        result = make_market_data(prices).fetch(model)

        vfinx_avail = result.availability["VFINX"]
        after_valid_to = vfinx_avail[vfinx_avail.index > pd.Timestamp("2018-12-31")]
        assert not after_valid_to.any(), "VFINX should be unavailable after valid_to"


# ---------------------------------------------------------------------------
# Returns computation
# ---------------------------------------------------------------------------


class TestReturnsComputation:
    def test_returns_same_shape_as_prices(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert result.returns.shape == result.prices.shape

    def test_first_return_row_is_nan(self, basic_model):
        """pct_change() produces NaN for the first row."""
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert result.returns.iloc[0].isna().all()

    def test_returns_are_correct_pct_change(self, basic_model):
        """Spot-check: returns[t] == (price[t] - price[t-1]) / price[t-1]."""
        result = make_market_data(default_price_map()).fetch(basic_model)

        prices = result.prices["SPY"]
        returns = result.returns["SPY"]

        idx = 5
        expected = (prices.iloc[idx] - prices.iloc[idx - 1]) / prices.iloc[idx - 1]
        assert returns.iloc[idx] == pytest.approx(expected)


# ---------------------------------------------------------------------------
# Helper: build a price map where one ticker has extra calendar-day rows
# that equity tickers don't have, mimicking the FRED|DTB3 / equity join.
# ---------------------------------------------------------------------------


def _make_calendar_day_prices(
    ticker: str, start: str, end: str, start_price: float = 1.0
) -> pd.DataFrame:
    """
    Like make_daily_prices() but indexed on ALL calendar days (not just
    business days).  Simulates a source like FRED DTB3 that includes
    holiday rows equity sources omit.
    """
    idx = pd.date_range(start, end, freq="D")  # calendar days, not "B"
    n = len(idx)
    adj_close = [start_price + i * 0.0001 for i in range(n)]
    return pd.DataFrame(
        {
            "ticker": ticker,
            "open": adj_close,
            "high": adj_close,
            "low": adj_close,
            "close": adj_close,
            "volume": [0] * n,
            "adj_close": adj_close,
        },
        index=pd.DatetimeIndex(idx, name="date"),
    )


def _make_model_with_rf(rf_ticker: str, rf_source: str) -> Model:
    """
    Minimal model with SPY offensive, BIL defensive, and a configurable
    risk-free ticker.  Covers 2018 to catch a few New Year's Day / holiday
    rows that equity sources skip.
    """
    return Model(
        name="ffill_test",
        description="",
        strategy="XDM",
        link=None,
        possession_tickers=[],
        offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
        defensive_tickers=[TickerConfig(ticker="BIL", source="YF")],
        trading_frequency="ME",
        num_assets=1,
        warmup_days=124,
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[3], units=["M"], weights=[100])
        ),
        start_date=date(2018, 1, 1),
        end_date=date(2018, 12, 31),
        start_balance=10_000.0,
        risk_free_ticker=TickerConfig(ticker=rf_ticker, source=rf_source),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        source="YF",
    )


# ===========================================================================
# TestAvailabilityMaskNaN
#
# Guards the fix where ffill() was moved to AFTER _build_availability_mask()
# so that injected NaN prices are still seen as unavailable.
# ===========================================================================


class TestAvailabilityMaskNaN:
    """
    A NaN price on a specific date must produce False in the availability
    mask even though prices.ffill() runs after the mask is captured.

    Before the fix, ffill() ran inside _build_price_matrix(), so by the
    time _build_availability_mask() called prices.notna() the NaN was
    already gone and the cell incorrectly read True.
    """

    def test_nan_price_produces_false_in_availability(self, basic_model):
        """
        Inject a NaN on a known business day; confirm availability is False
        for that ticker on that date.
        """
        prices = default_price_map()
        nan_date = "2016-06-01"  # Wednesday — present in the "B" index
        prices["IEF"].loc[nan_date, "adj_close"] = float("nan")

        result = make_market_data(prices).fetch(basic_model)

        assert (
            nan_date in result.availability["IEF"].index.strftime("%Y-%m-%d").tolist()
        ), "NaN injection date not present in windowed result"
        assert not result.availability["IEF"].at[pd.Timestamp(nan_date)], (
            "IEF should be unavailable on the NaN-injected date"
        )

    def test_nan_does_not_propagate_into_availability_neighbours(self, basic_model):
        """
        The NaN mask must be localised to the injected date only.
        Adjacent dates (day before and day after) must remain True,
        confirming that ffill() fills prices without widening the mask.
        """
        prices = default_price_map()
        nan_date = pd.Timestamp("2016-06-01")
        prices["IEF"].loc[nan_date, "adj_close"] = float("nan")

        result = make_market_data(prices).fetch(basic_model)

        ief_avail = result.availability["IEF"]
        idx = ief_avail.index

        # Find the positions immediately before and after the NaN date
        nan_pos = idx.get_loc(nan_date)
        if nan_pos > 0:
            assert ief_avail.iloc[nan_pos - 1], (
                "Date before NaN injection should remain available"
            )
        if nan_pos < len(idx) - 1:
            assert ief_avail.iloc[nan_pos + 1], (
                "Date after NaN injection should remain available"
            )

    def test_nan_price_still_filled_in_prices_df(self, basic_model):
        """
        Although the availability mask records the NaN date as unavailable,
        the returned prices DataFrame must have the NaN forward-filled so
        that pct_change() and downstream rf_returns computation see no gaps.
        """
        prices = default_price_map()
        nan_date = "2016-06-01"
        prices["IEF"].loc[nan_date, "adj_close"] = float("nan")

        result = make_market_data(prices).fetch(basic_model)

        # The NaN must be filled in result.prices (ffill ran after mask capture)
        assert not result.prices["IEF"].isna().any(), (
            "prices['IEF'] must have no NaN after ffill — pct_change needs clean data"
        )

    def test_multiple_nan_dates_all_marked_unavailable(self, basic_model):
        """
        Multiple NaN injections on different dates must each independently
        produce False in availability.
        """
        prices = default_price_map()
        nan_dates = ["2016-06-01", "2017-03-15", "2018-09-05"]
        for d in nan_dates:
            prices["IEF"].loc[d, "adj_close"] = float("nan")

        result = make_market_data(prices).fetch(basic_model)

        ief_avail = result.availability["IEF"]
        for d in nan_dates:
            assert pd.Timestamp(d) in ief_avail.index, (
                f"NaN injection date {d} must be inside the windowed result"
            )
            assert not ief_avail.at[pd.Timestamp(d)], (
                f"IEF should be unavailable on NaN-injected date {d}"
            )


# ===========================================================================
# TestFfillCalendarMismatch
#
# Guards the FRED|DTB3 fix: a ticker indexed on calendar days (including
# holidays) introduces NaN rows for all other tickers after the outer join.
# Those NaNs must be filled in the final prices DataFrame.
# ===========================================================================


class TestFfillCalendarMismatch:
    """
    When a risk-free ticker (e.g. FRED|DTB3) is indexed on calendar days
    and equity tickers are indexed on business days only, the outer join
    produces rows on holidays where equity prices are NaN.

    ffill() must fill those holiday rows so that:
      - result.prices has no NaN for equity tickers on holiday rows
      - result.returns has no NaN (beyond the unavoidable first-row NaN)
        attributable to the calendar mismatch

    The availability mask for equity tickers is unaffected: holiday rows
    are genuine equity non-trading days and are masked by valid_from/valid_to
    logic or simply absent from the equity index, not by NaN injection.
    """

    def _make_price_map_with_calendar_rf(self) -> dict[str, pd.DataFrame]:
        """
        SPY and BIL on business-day index; DTB3 on calendar-day index.
        Covers 2018 so New Year's Day (2018-01-01, Monday) is included
        in the DTB3 series but absent from the SPY/BIL business-day index.
        """
        return {
            "SPY": make_daily_prices(
                "SPY", "2014-01-02", "2018-12-31", start_price=100.0
            ),
            "BIL": make_daily_prices(
                "BIL", "2014-01-02", "2018-12-31", start_price=50.0
            ),
            "DTB3": _make_calendar_day_prices("DTB3", "2014-01-01", "2018-12-31"),
        }

    def test_no_nan_in_prices_after_calendar_join(self):
        """
        After fetching a model whose RF ticker has calendar-day rows,
        result.prices must contain no NaN values (ffill filled the gaps).
        """
        model = _make_model_with_rf("DTB3", "FRED")
        price_map = self._make_price_map_with_calendar_rf()
        result = make_market_data(price_map).fetch(model)

        assert not result.prices.isna().any().any(), (
            "result.prices must have no NaN after calendar-mismatch ffill"
        )

    def test_returns_has_no_interior_nan(self):
        """
        result.returns may have NaN only in the very first row (pct_change
        produces NaN at t=0).  No interior NaN should exist as a result of
        calendar-mismatch gaps.
        """
        model = _make_model_with_rf("DTB3", "FRED")
        price_map = self._make_price_map_with_calendar_rf()
        result = make_market_data(price_map).fetch(model)

        interior_returns = result.returns.iloc[1:]  # skip the inevitable first-row NaN
        assert not interior_returns.isna().any().any(), (
            "result.returns must have no interior NaN caused by calendar-mismatch gaps"
        )

    def test_business_day_equity_prices_unchanged_by_ffill(self):
        """
        ffill() must only fill NaN cells; it must not overwrite real equity
        prices on genuine trading days.  Spot-check: the first business day
        of 2018 (2018-01-02) must carry the original SPY price, not a
        forward-filled holiday value.
        """
        model = _make_model_with_rf("DTB3", "FRED")
        price_map = self._make_price_map_with_calendar_rf()
        result = make_market_data(price_map).fetch(model)

        first_bday_2018 = pd.Timestamp("2018-01-02")
        assert first_bday_2018 in result.prices.index, (
            "First business day of 2018 must be inside the windowed result"
        )
        spy_price = result.prices.loc[first_bday_2018, "SPY"]
        # The synthetic series increments 1.0 per business day from
        # 2014-01-02 at 100.0 — compute the exact expected value and assert
        # it, proving ffill did not overwrite a genuine trading-day price
        # with the holiday row's forward-filled value.
        n_bdays_before = len(pd.date_range("2014-01-02", "2018-01-01", freq="B"))
        expected = 100.0 + n_bdays_before
        assert spy_price == pytest.approx(expected), (
            "SPY price on a genuine trading day must be the original value, not an ffill overwrite"
        )


class TestSelectiveFfill:
    """
    Guards the selective ffill logic: calendar-mismatch NaNs on foreign rows
    are filled; genuine NaN gaps on native trading days are preserved for the
    availability mask.
    """

    def test_genuine_nan_preserved_calendar_nan_filled(self, basic_model):
        """
        SPY has a genuine NaN on a native business day (2018-06-01).
        DTB3 has calendar-day rows that SPY doesn't (holiday rows).
        After _build_price_matrix():
          - SPY's genuine NaN is still NaN (availability mask will catch it)
          - SPY's value on DTB3-only holiday rows is filled
        """
        prices = {
            "SPY": make_daily_prices(
                "SPY", "2014-01-02", "2018-12-31", start_price=100.0
            ),
            "BIL": make_daily_prices(
                "BIL", "2014-01-02", "2018-12-31", start_price=50.0
            ),
            "DTB3": _make_calendar_day_prices("DTB3", "2014-01-01", "2018-12-31"),
        }
        # Inject a genuine NaN on a native SPY trading day
        genuine_nan_date = "2018-06-01"
        prices["SPY"].loc[genuine_nan_date, "adj_close"] = float("nan")

        model = _make_model_with_rf("DTB3", "FRED")
        result = make_market_data(prices).fetch(model)

        # Genuine NaN → availability False
        ts = pd.Timestamp(genuine_nan_date)
        assert ts in result.availability.index, (
            "Genuine NaN date must be inside the windowed result"
        )
        assert not result.availability.loc[ts, "SPY"], (
            "SPY must be unavailable on genuine NaN date"
        )

        # This must be filled before availability is captured. Checking final
        # prices would be insufficient because the later general ffill repairs
        # interior calendar mismatches too.
        interior_foreign_date = pd.Timestamp("2018-01-06")
        assert interior_foreign_date not in prices["SPY"].index
        assert result.availability.loc[interior_foreign_date, "SPY"], (
            "SPY must be available on an interior calendar-mismatch row"
        )

        # Calendar-mismatch rows → prices filled, no NaN for DTB3-origin rows
        native_spy_idx = pd.date_range("2014-01-02", "2018-12-31", freq="B")
        foreign_rows = result.prices.index[~result.prices.index.isin(native_spy_idx)]
        assert len(foreign_rows) > 0, (
            "The calendar-day RF ticker must contribute holiday rows to the join"
        )
        assert not result.prices.loc[foreign_rows, "SPY"].isna().any(), (
            "SPY must have no NaN on calendar-mismatch (foreign) rows"
        )

    def test_valid_to_mid_series_does_not_create_fatal_internal_gap(self):
        """
        The selective-fill bound is the non-NaN native span, not the
        validity-filtered observation_bounds span. Foreign rows between native
        observations that straddle valid_to must therefore be filled before
        coverage scanning, while availability still enforces valid_to.
        """
        stale_index = pd.DatetimeIndex(
            ["2017-12-31", "2018-01-31", "2018-04-30"], name="date"
        )
        prices = {
            "STALE": pd.DataFrame(
                {
                    "ticker": ["STALE"] * len(stale_index),
                    "adj_close": [99.0, 100.0, 103.0],
                },
                index=stale_index,
            ),
            "SPY": make_daily_prices("SPY", "2017-12-01", "2018-04-30"),
        }
        model = Model(
            name="valid_to_selective_fill",
            description="",
            strategy="ASSET",
            tickers=[
                TickerConfig(ticker="STALE", source="PV", valid_to=date(2018, 1, 31))
            ],
            trading_frequency="ME",
            start_date=date(2018, 1, 1),
            end_date=date(2018, 4, 30),
            risk_free_ticker=TickerConfig(ticker="SPY", source="YF"),
            benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        )

        # A validity-filtered selective-fill bound would raise
        # DataCoverageError here before fetch() could return.
        result = make_market_data(prices).fetch(model)

        straddling = result.prices.loc["2018-02-01":"2018-04-29", "STALE"]
        assert straddling.notna().all()
        out_of_validity = result.availability.loc["2018-02-01":, "STALE"]
        assert not out_of_validity.any()

    def test_leading_foreign_rows_remain_unavailable(self, basic_model):
        prices = default_price_map()
        prices["IEF"] = make_daily_prices("IEF", "2018-01-02", "2024-12-31")

        result = make_market_data(prices).fetch(basic_model)

        leading = result.availability.loc[
            result.availability.index < pd.Timestamp("2018-01-02"), "IEF"
        ]
        assert not leading.empty
        assert not leading.any()


# ---------------------------------------------------------------------------
# source_frequencies: populated on PriceData
# ---------------------------------------------------------------------------


class TestSourceFrequencies:
    def test_source_frequencies_present_on_price_data(self, basic_model):
        """PriceData must carry a source_frequencies dict."""
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert hasattr(result, "source_frequencies")
        assert isinstance(result.source_frequencies, dict)

    def test_source_frequencies_covers_all_tickers(self, basic_model):
        """Every ticker in PriceData.tickers must have an entry."""
        result = make_market_data(default_price_map()).fetch(basic_model)
        for ticker in result.tickers:
            assert ticker in result.source_frequencies, (
                f"Ticker '{ticker}' missing from source_frequencies"
            )

    def test_no_registry_defaults_all_to_D(self, basic_model):
        """
        When no registry is provided (stub fetcher scenario), all tickers
        must default to 'D'. This covers the common test pattern where
        sources are not registered.
        """
        result = make_market_data(default_price_map(), registry={}).fetch(basic_model)
        for ticker, freq in result.source_frequencies.items():
            assert freq == "D", f"Expected 'D' for {ticker}, got '{freq}'"

    def test_daily_source_recorded_as_D(self, basic_model):
        """A source with source_frequency='D' must produce 'D' entries."""
        daily_source = MagicMock(spec=BaseSource)
        daily_source.source_frequency = "D"
        daily_source.frequency_for.return_value = "D"

        registry = {"YF": daily_source, "FRED": daily_source}
        result = make_market_data(default_price_map(), registry=registry).fetch(
            basic_model
        )

        assert result.source_frequencies["SPY"] == "D"
        assert result.source_frequencies["IEF"] == "D"

    def test_monthly_source_recorded_as_ME(self, basic_model):
        """A source with source_frequency='ME' must produce 'ME' entries."""
        monthly_source = MagicMock(spec=BaseSource)
        monthly_source.source_frequency = "ME"
        monthly_source.frequency_for.return_value = "ME"

        daily_source = MagicMock(spec=BaseSource)
        daily_source.source_frequency = "D"
        daily_source.frequency_for.return_value = "D"

        # basic_model: SPY/IEF/BIL on YF (daily), TB3MS on FRED (daily)
        # Override FRED to be monthly for this test
        registry = {"YF": daily_source, "FRED": monthly_source}
        result = make_market_data(default_price_map(), registry=registry).fetch(
            basic_model
        )

        assert result.source_frequencies["TB3MS"] == "ME"
        assert result.source_frequencies["SPY"] == "D"

    def test_mixed_frequencies_recorded_correctly(self):
        """
        A model with both daily and monthly sources must record each
        ticker's frequency independently.
        """
        monthly_source = MagicMock(spec=BaseSource)
        monthly_source.source_frequency = "ME"
        monthly_source.frequency_for.return_value = "ME"

        daily_source = MagicMock(spec=BaseSource)
        daily_source.source_frequency = "D"
        daily_source.frequency_for.return_value = "D"

        registry = {"PV": monthly_source, "YF": daily_source}

        price_map = {
            "SPY": make_daily_prices("SPY", "2010-01-04", "2023-12-31"),
            "CASH": make_daily_prices("CASH", "2010-01-04", "2023-12-31"),
        }

        model = Model(
            name="mixed_freq_test",
            description="",
            strategy="XDM",
            offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
            defensive_tickers=[TickerConfig(ticker="CASH", source="PV")],
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        )

        result = make_market_data(price_map, registry=registry).fetch(model)

        assert result.source_frequencies["SPY"] == "D"
        assert result.source_frequencies["CASH"] == "ME"


# ---------------------------------------------------------------------------
# source_tickers: backfill provenance threading
# ---------------------------------------------------------------------------


def _make_spliced_price_df(
    canonical: str,
    backfill: str,
    splice_date: str,
    start: str,
    end: str,
) -> pd.DataFrame:
    """
    Build a synthetic spliced DataFrame that mimics what splice() produces.
    Rows before splice_date have ticker=backfill; rows from splice_date onward
    have ticker=canonical.
    """
    splice_ts = pd.Timestamp(splice_date)
    pre_idx = pd.date_range(start, splice_ts - pd.Timedelta(days=1), freq="B")
    post_idx = pd.date_range(splice_ts, end, freq="B")
    full_idx = pre_idx.append(post_idx)
    n = len(full_idx)
    adj_close = [100.0 + i for i in range(n)]
    ticker_col = [backfill] * len(pre_idx) + [canonical] * len(post_idx)
    return pd.DataFrame(
        {"ticker": ticker_col, "adj_close": adj_close},
        index=pd.DatetimeIndex(full_idx, name="date"),
    )


def _make_provenance_model() -> Model:
    return Model(
        name="provenance_test",
        description="",
        strategy="XDM",
        link=None,
        possession_tickers=[],
        offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
        defensive_tickers=[TickerConfig(ticker="IEF", source="YF")],
        trading_frequency="ME",
        num_assets=1,
        warmup_days=124,
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[3], units=["M"], weights=[100])
        ),
        start_date=date(2010, 1, 1),
        end_date=date(2020, 12, 31),
        start_balance=10_000.0,
        risk_free_ticker=TickerConfig(ticker="BIL", source="YF"),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        source="YF",
    )


def _make_backfill_price_map() -> dict[str, pd.DataFrame]:
    """SPY is a spliced series: VFINX rows before 2015, SPY rows from 2015 onward."""
    spliced_spy = _make_spliced_price_df(
        canonical="SPY",
        backfill="VFINX",
        splice_date="2015-01-01",
        start="2009-01-02",
        end="2020-12-31",
    )
    return {
        "SPY": spliced_spy,
        "IEF": make_daily_prices("IEF", "2009-01-02", "2020-12-31"),
        "BIL": make_daily_prices("BIL", "2009-01-02", "2020-12-31"),
    }


class TestSourceTickerProvenance:
    def test_source_tickers_none_when_no_backfill(self, basic_model):
        result = make_market_data(default_price_map()).fetch(basic_model)
        assert result.source_tickers is None

    def test_source_tickers_populated_when_backfill_present(self):
        model = _make_provenance_model()
        result = make_market_data(_make_backfill_price_map()).fetch(model)

        assert result.source_tickers is not None
        spy_prov = result.source_tickers["SPY"]
        early = spy_prov[spy_prov.index < pd.Timestamp("2015-01-01")].dropna()
        late = spy_prov[spy_prov.index >= pd.Timestamp("2015-01-01")].dropna()
        assert (early == "VFINX").all()
        assert (late == "SPY").all()

    def test_source_tickers_matches_prices_index(self):
        model = _make_provenance_model()
        result = make_market_data(_make_backfill_price_map()).fetch(model)

        assert result.source_tickers is not None
        assert result.source_tickers.index.equals(result.prices.index)

    def test_source_tickers_columns_match_prices_columns(self):
        model = _make_provenance_model()
        result = make_market_data(_make_backfill_price_map()).fetch(model)

        assert result.source_tickers is not None
        assert set(result.source_tickers.columns) == set(result.prices.columns)

    def test_source_tickers_none_when_all_tickers_match_canonical(self):
        # ticker column exists and equals the canonical key on every row — no backfill
        price_map = {
            "SPY": make_daily_prices("SPY", "2009-01-02", "2020-12-31"),
            "IEF": make_daily_prices("IEF", "2009-01-02", "2020-12-31"),
            "BIL": make_daily_prices("BIL", "2009-01-02", "2020-12-31"),
        }
        model = _make_provenance_model()
        result = make_market_data(price_map).fetch(model)
        assert result.source_tickers is None

    def test_source_tickers_none_for_unequal_end_without_backfill(self):
        price_map = {
            "SPY": make_daily_prices("SPY", "2009-01-02", "2020-12-31"),
            "IEF": make_daily_prices("IEF", "2009-01-02", "2019-12-31"),
            "BIL": make_daily_prices("BIL", "2009-01-02", "2020-12-31"),
        }

        result = make_market_data(price_map).fetch(_make_provenance_model())

        assert result.source_tickers is None


# ---------------------------------------------------------------------------
# _warmup_start(): unit-aware, frequency-independent warmup window
# ---------------------------------------------------------------------------


class TestWarmupStart:
    @pytest.mark.parametrize("frequency", ["ME", "W-FRI", "D"])
    def test_monthly_unit_span_is_frequency_independent(self, basic_model, frequency):
        model = replace(
            basic_model,
            trading_frequency=frequency,
            warmup_days=(12 + 1) * 31,
        )

        result = make_market_data({})._warmup_start(model)

        assert result == model.start_date - timedelta(days=403)

    def test_long_daily_lbp_has_score_on_first_live_holiday_aware_date(
        self, basic_model
    ):
        business_day = CustomBusinessDay(calendar=USFederalHolidayCalendar())
        index = pd.date_range("2020-01-02", "2022-03-31", freq=business_day)
        price_map = {}
        for offset, ticker in enumerate(["SPY", "IEF", "BIL", "TB3MS"]):
            price_map[ticker] = pd.DataFrame(
                {
                    "ticker": ticker,
                    "adj_close": 100.0 + offset + np.arange(len(index), dtype=float),
                },
                index=pd.DatetimeIndex(index, name="date"),
            )
        model = replace(
            basic_model,
            start_date=date(2022, 1, 3),
            end_date=date(2022, 3, 31),
            trading_frequency="D",
            warmup_days=(200 + 1) * 2,
            taa_config=TaaConfig(
                default_lbp=LbpConfig(
                    lengths=[200],
                    units=["D"],
                    weights=[100],
                )
            ),
        )

        prices = make_market_data(price_map).fetch(model)
        scores = IndicatorLayer().compute(prices, model).by_universe["offensive"]

        assert scores.loc[pd.Timestamp(model.start_date)].notna().all()


# ---------------------------------------------------------------------------
# Inflation observation provenance and graceful fetch degradation
# ---------------------------------------------------------------------------


class TestInflationObservationBounds:
    @staticmethod
    def _monthly_cpi(
        start: str = "2013-12-31", end: str = "2023-12-31"
    ) -> pd.DataFrame:
        index = pd.date_range(start, end, freq="ME")
        return pd.DataFrame(
            {"adj_close": [100.0 + i for i in range(len(index))]},
            index=pd.DatetimeIndex(index, name="date"),
        )

    def test_bounds_use_non_nan_native_observations(self, basic_model):
        prices = default_price_map()
        cpi = self._monthly_cpi()
        cpi.loc[pd.Timestamp("2023-12-31"), "adj_close"] = float("nan")
        prices["CPIAUCSL"] = cpi

        result = make_market_data(prices).fetch(basic_model)

        assert result.observation_bounds["CPIAUCSL"] == (
            pd.Timestamp("2013-12-31"),
            pd.Timestamp("2023-11-30"),
        )
        assert not result.availability.loc["2023-12", "CPIAUCSL"].any()
        assert result.prices.loc["2023-12", "CPIAUCSL"].notna().all()

    def test_valid_dates_filter_actual_observations_without_clamping(self, basic_model):
        prices = default_price_map()
        prices["CPIAUCSL"] = self._monthly_cpi()
        model = replace(
            basic_model,
            inflation_ticker=TickerConfig(
                ticker="CPIAUCSL",
                source="FRED",
                valid_from=date(2014, 1, 15),
                valid_to=date(2023, 11, 15),
            ),
        )

        result = make_market_data(prices).fetch(model)

        assert result.observation_bounds["CPIAUCSL"] == (
            pd.Timestamp("2014-01-31"),
            pd.Timestamp("2023-10-31"),
        )

    def test_ticker_with_no_surviving_observation_is_omitted(self, basic_model):
        prices = default_price_map()
        prices["CPIAUCSL"] = self._monthly_cpi()
        prices["CPIAUCSL"]["adj_close"] = float("nan")

        result = make_market_data(prices).fetch(basic_model)

        assert "CPIAUCSL" not in result.observation_bounds
        assert not result.availability["CPIAUCSL"].any()
        assert result.prices["CPIAUCSL"].isna().all()

    def test_default_price_data_bounds_are_independent_empty_dicts(self):
        empty = pd.DataFrame()
        first = PriceData(
            prices=empty,
            returns=empty,
            availability=empty,
            date_range=(date(2020, 1, 1), date(2020, 1, 1)),
            tickers=[],
            source_frequencies={},
        )
        second = PriceData(
            prices=empty,
            returns=empty,
            availability=empty,
            date_range=(date(2020, 1, 1), date(2020, 1, 1)),
            tickers=[],
            source_frequencies={},
        )
        first.observation_bounds["X"] = (
            pd.Timestamp("2020-01-01"),
            pd.Timestamp("2020-01-01"),
        )
        assert second.observation_bounds == {}


class TestInflationFetchDegradation:
    @staticmethod
    def _missing_fetcher(missing_ticker: str) -> Fetcher:
        prices = default_price_map()
        fetcher = MagicMock(spec=Fetcher)

        def fetch(config: TickerConfig) -> pd.DataFrame:
            if config.ticker == missing_ticker:
                raise FileNotFoundError(config.ticker)
            return prices[config.ticker]

        fetcher.fetch.side_effect = fetch
        return fetcher

    def test_inflation_only_missing_file_is_nonfatal(self, basic_model, caplog):
        model = replace(
            basic_model,
            inflation_ticker=TickerConfig(ticker="MISSING_INFLATION", source="CSV"),
        )
        market_data = MarketData(fetcher=self._missing_fetcher("MISSING_INFLATION"))
        with caplog.at_level(logging.WARNING):
            result = market_data.fetch(model)
        assert "MISSING_INFLATION" not in result.prices
        assert "Inflation data unavailable" in caplog.text

    def test_missing_custom_inflation_degrades_to_nan(
        self,
        basic_model,
        tmp_path,
    ):
        prices = default_price_map()
        ordinary_source = MagicMock(spec=BaseSource)
        ordinary_source.fetch.side_effect = lambda ticker: prices[ticker]
        ordinary_source.frequency_for.return_value = "D"
        registry = {
            "YF": ordinary_source,
            "FRED": ordinary_source,
            "CSV": CsvSource(data_dir=tmp_path / "empty-csv-data"),
        }
        fetcher = Fetcher(registry=registry, cache_dir=tmp_path / "cache")
        model = replace(
            basic_model,
            inflation_ticker=TickerConfig(ticker="MISSING_INFLATION", source="CSV"),
        )

        result = MarketData(fetcher=fetcher, registry=registry).fetch(model)
        live_index = result.prices.resample("ME").last().index
        live_index = live_index[
            (live_index.date >= model.start_date) & (live_index.date <= model.end_date)
        ]
        baseline_month, window_end_month = _calendar_window(live_index, "ME")
        inflation = _compute_monthly_inflation(
            result,
            "MISSING_INFLATION",
            baseline_month,
            window_end_month,
        )

        assert "MISSING_INFLATION" not in result.prices
        assert inflation.isna().all()

    def test_shared_real_role_missing_file_still_raises(self, basic_model):
        missing_inflation = TickerConfig(ticker="MISSING_INFLATION", source="CSV")
        model = replace(
            basic_model,
            inflation_ticker=missing_inflation,
            offensive_tickers=[
                missing_inflation,
                *basic_model.offensive_tickers,
            ],
        )
        market_data = MarketData(fetcher=self._missing_fetcher("MISSING_INFLATION"))
        with pytest.raises(FileNotFoundError, match="MISSING_INFLATION"):
            market_data.fetch(model)

    def test_non_inflation_missing_file_still_raises(self, basic_model):
        market_data = MarketData(fetcher=self._missing_fetcher("IEF"))
        with pytest.raises(FileNotFoundError, match="IEF"):
            market_data.fetch(basic_model)


class TestInflationWindowWidening:
    @pytest.mark.parametrize("frequency", ["D", "W-FRI"])
    def test_midmonth_start_has_complete_inflation_and_finite_real_cagr(
        self,
        basic_model,
        frequency,
    ):
        prices = default_price_map()
        cpi_index = pd.date_range("2019-01-31", "2019-08-31", freq="ME")
        prices["CPIAUCSL"] = pd.DataFrame(
            {"adj_close": 100.0 * (1.002 ** pd.RangeIndex(len(cpi_index)))},
            index=pd.DatetimeIndex(cpi_index, name="date"),
        )
        model = replace(
            basic_model,
            trading_frequency=frequency,
            warmup_days=0,
            start_date=date(2019, 6, 10),
            end_date=date(2019, 8, 31),
        )

        price_data = make_market_data(prices).fetch(model)
        live_index = price_data.prices.resample(frequency).last().index
        live_index = live_index[
            (live_index.date >= model.start_date) & (live_index.date <= model.end_date)
        ]
        baseline_month, window_end_month = _calendar_window(live_index, frequency)
        inflation = _compute_monthly_inflation(
            price_data,
            "CPIAUCSL",
            baseline_month,
            window_end_month,
        )

        assert inflation.notna().all()
        nominal = pd.Series(0.001, index=live_index)
        metrics = _compute_metrics(
            portfolio_value=model.start_balance * (1.0 + nominal).cumprod(),
            period_returns=nominal,
            rf_returns=pd.Series(0.0, index=live_index),
            benchmark_returns=nominal,
            periods_per_year=_get_periods_per_year(frequency),
            start_balance=model.start_balance,
            model_name=model.name,
            run_context=RunContext(
                run_id="inflation_window",
                timestamp=datetime(2026, 7, 30),
            ),
            is_benchmark=False,
            monthly_inflation=inflation,
            coverage=_classify_inflation_coverage(
                inflation,
                price_data.observation_bounds.get("CPIAUCSL"),
                baseline_month,
                window_end_month,
            ),
            inflation_bounds=price_data.observation_bounds.get("CPIAUCSL"),
        )
        assert pd.notna(metrics.real_cagr)


# ---------------------------------------------------------------------------
# Ticker DataFrame missing adj_close: excluded with a warning
# ---------------------------------------------------------------------------


class TestMissingAdjClose:
    def test_ticker_without_adj_close_excluded_and_warned(self, basic_model, caplog):
        import logging

        prices = default_price_map()
        prices["IEF"] = prices["IEF"].drop(columns=["adj_close"])

        with caplog.at_level(logging.WARNING, logger="tassall.market_data.market_data"):
            result = make_market_data(prices).fetch(basic_model)

        assert "IEF" not in result.tickers
        assert "IEF" not in result.prices.columns
        assert "IEF" in caplog.text and "adj_close" in caplog.text

    def test_remaining_tickers_unaffected(self, basic_model):
        prices = default_price_map()
        prices["IEF"] = prices["IEF"].drop(columns=["adj_close"])

        result = make_market_data(prices).fetch(basic_model)

        assert {"SPY", "BIL", "TB3MS"} <= set(result.tickers)
        assert not result.prices["SPY"].isna().any()


# ---------------------------------------------------------------------------
# DataCoverageError propagates through MarketData.fetch()
# ---------------------------------------------------------------------------


class TestCoverageErrorThroughFetch:
    def test_significant_internal_gap_aborts_fetch(self, basic_model):
        """
        A ~4-month NaN run on a universe ticker inside the simulation window
        must raise DataCoverageError from fetch() itself (genuine native-day
        NaNs survive the selective ffill and reach _check_coverage).
        """
        from tassall.market_data import DataCoverageError

        prices = default_price_map()
        prices["IEF"].loc["2016-06-01":"2016-09-30", "adj_close"] = float("nan")

        with pytest.raises(DataCoverageError, match="IEF"):
            make_market_data(prices).fetch(basic_model)


def _assert_price_data_equal(actual: PriceData, expected: PriceData) -> None:
    """Compare every PriceData field with its contract-appropriate semantics."""
    assert np.allclose(actual.prices, expected.prices, equal_nan=True)
    assert np.allclose(actual.returns, expected.returns, equal_nan=True)
    assert actual.availability.equals(expected.availability)
    assert actual.date_range == expected.date_range
    assert actual.tickers == expected.tickers
    assert actual.source_frequencies == expected.source_frequencies
    assert actual.trading_calendar.equals(expected.trading_calendar)
    assert actual.observation_bounds == expected.observation_bounds
    assert actual.coverage_gaps == expected.coverage_gaps
    if actual.source_tickers is None or expected.source_tickers is None:
        assert actual.source_tickers is None and expected.source_tickers is None
    else:
        assert actual.source_tickers.equals(expected.source_tickers)


class TestPriceDataBatchMemo:
    def test_same_key_reuses_identity_and_assembles_once(self, basic_model):
        market_data = make_market_data(default_price_map())
        with patch.object(
            market_data,
            "_build_price_matrix",
            wraps=market_data._build_price_matrix,
        ) as assemble:
            first = market_data.fetch(basic_model)
            second = market_data.fetch(basic_model)

        assert second is first
        assert assemble.call_count == 1

    @pytest.mark.parametrize(
        "determinant",
        [
            "start_date",
            "end_date",
            "warmup_days",
            "trading_frequency",
            "universe_membership",
            "source",
            "valid_from",
            "valid_to",
            "multi_hop_backfill",
            "risk_free",
            "benchmark",
            "inflation",
        ],
    )
    def test_each_fetch_determinant_causes_a_miss(self, basic_model, determinant):
        first_offensive = basic_model.offensive_tickers[0]
        changed_offensive = first_offensive
        changes: dict[str, object] = {}

        if determinant == "start_date":
            changes["start_date"] = date(2016, 1, 1)
        elif determinant == "end_date":
            changes["end_date"] = date(2022, 12, 31)
        elif determinant == "warmup_days":
            changes["warmup_days"] = 217
        elif determinant == "trading_frequency":
            changes["trading_frequency"] = "W-FRI"
        elif determinant == "universe_membership":
            changed_offensive = replace(
                first_offensive,
                membership=((date(2020, 1, 1), None),),
            )
        elif determinant == "source":
            changed_offensive = replace(first_offensive, source="TIINGO")
        elif determinant == "valid_from":
            changed_offensive = replace(first_offensive, valid_from=date(2015, 2, 1))
        elif determinant == "valid_to":
            changed_offensive = replace(first_offensive, valid_to=date(2023, 11, 30))
        elif determinant == "multi_hop_backfill":
            changed_offensive = replace(
                first_offensive,
                backfill=TickerConfig(
                    ticker="VFINX",
                    source="YF",
                    backfill=TickerConfig(ticker="OLD_SPY", source="CSV"),
                ),
            )
        elif determinant == "risk_free":
            changes["risk_free_ticker"] = TickerConfig(ticker="BIL", source="YF")
        elif determinant == "benchmark":
            changes["benchmark_ticker"] = TickerConfig(ticker="IEF", source="YF")
        elif determinant == "inflation":
            changes["inflation_ticker"] = TickerConfig(ticker="BIL", source="YF")

        if changed_offensive is not first_offensive:
            changes["offensive_tickers"] = [
                changed_offensive,
                *basic_model.offensive_tickers[1:],
            ]
        changed_model = replace(basic_model, **changes)
        market_data = make_market_data(default_price_map())

        with patch.object(
            market_data,
            "_build_price_matrix",
            wraps=market_data._build_price_matrix,
        ) as assemble:
            first = market_data.fetch(basic_model)
            second = market_data.fetch(changed_model)

        assert second is not first
        assert assemble.call_count == 2
        if determinant == "universe_membership":
            assert bool(first.availability.loc["2019-12-31", "SPY"])
            assert not bool(second.availability.loc["2019-12-31", "SPY"])

    def test_role_collision_does_not_reuse_coverage_result(self):
        refs = {
            ticker: TickerConfig(ticker=ticker, source="YF")
            for ticker in ("A", "B", "C", "D")
        }
        common = {
            "name": "role_collision",
            "description": "",
            "strategy": "ASSET",
            "start_date": date(2020, 1, 1),
            "end_date": date(2020, 12, 31),
            "trading_frequency": "ME",
        }
        universe_b = Model(
            **common,
            tickers=[refs["A"], refs["B"]],
            risk_free_ticker=refs["C"],
            benchmark_ticker=refs["D"],
            inflation_ticker=refs["C"],
        )
        reference_b = Model(
            **common,
            tickers=[refs["A"]],
            risk_free_ticker=refs["B"],
            benchmark_ticker=refs["C"],
            inflation_ticker=refs["D"],
        )
        price_map = {
            ticker: make_daily_prices(
                ticker,
                "2019-01-02",
                "2020-06-30" if ticker == "B" else "2020-12-31",
            )
            for ticker in refs
        }
        market_data = make_market_data(price_map)

        first = market_data.fetch(universe_b)
        second = market_data.fetch(reference_b)

        assert second is not first
        assert [gap.ticker for gap in first.coverage_gaps] == ["B"]
        assert second.coverage_gaps == []

    def test_cached_output_matches_fresh_assembly_across_full_contract(self):
        model = _make_provenance_model()
        market_data = make_market_data(_make_backfill_price_map())

        first = market_data.fetch(model)
        cached = market_data.fetch(model)
        fresh = make_market_data(_make_backfill_price_map()).fetch(model)

        assert cached is first
        _assert_price_data_equal(cached, fresh)

    def test_data_coverage_error_is_not_cached(self, basic_model):
        from tassall.market_data import DataCoverageError

        prices = default_price_map()
        prices["IEF"].loc["2016-06-01":"2016-09-30", "adj_close"] = float("nan")
        market_data = make_market_data(prices)
        with patch.object(
            market_data,
            "_build_price_matrix",
            wraps=market_data._build_price_matrix,
        ) as assemble:
            for _ in range(2):
                with pytest.raises(DataCoverageError, match="IEF"):
                    market_data.fetch(basic_model)

        assert assemble.call_count == 2

    def test_required_ticker_file_error_is_not_cached(self, basic_model):
        fetcher = TestInflationFetchDegradation._missing_fetcher("IEF")
        market_data = MarketData(fetcher=fetcher)

        for _ in range(2):
            with pytest.raises(FileNotFoundError, match="IEF"):
                market_data.fetch(basic_model)

        ief_calls = [
            item
            for item in fetcher.fetch.call_args_list
            if item.args[0].ticker == "IEF"
        ]
        assert len(ief_calls) == 2

    def test_optional_missing_inflation_result_is_cached(self, basic_model):
        model = replace(
            basic_model,
            inflation_ticker=TickerConfig(ticker="MISSING_INFLATION", source="CSV"),
        )
        market_data = MarketData(
            fetcher=TestInflationFetchDegradation._missing_fetcher("MISSING_INFLATION")
        )

        first = market_data.fetch(model)
        second = market_data.fetch(model)

        assert second is first

    def test_inflation_required_state_is_part_of_role_key(self, basic_model):
        inflation = TickerConfig(ticker="MISSING_INFLATION", source="CSV")
        optional_model = replace(basic_model, inflation_ticker=inflation)
        required_model = replace(
            optional_model,
            offensive_tickers=[inflation, *optional_model.offensive_tickers],
        )
        market_data = MarketData(
            fetcher=TestInflationFetchDegradation._missing_fetcher("MISSING_INFLATION")
        )

        optional = market_data.fetch(optional_model)
        with pytest.raises(FileNotFoundError, match="MISSING_INFLATION"):
            market_data.fetch(required_model)

        assert "MISSING_INFLATION" not in optional.prices


def test_full_pipeline_and_presentation_treat_price_data_as_read_only(tmp_path):
    model = _make_provenance_model()
    price_map = _make_backfill_price_map()
    price_map["IEF"] = price_map["IEF"].loc[:"2020-11-30"]
    price_data = make_market_data(price_map).fetch(model)
    assert price_data.source_tickers is not None
    assert price_data.source_frequencies
    assert price_data.observation_bounds
    assert price_data.coverage_gaps
    snapshot = copy.deepcopy(price_data)

    strategy = ExtendedDualMomentum(
        indicator_layer=IndicatorLayer(),
        signal_layer=SignalLayer(),
        decision_layer=DecisionLayer(),
        allocation_layer=AllocationLayer(),
        simulation_layer=SimulationLayer(),
    )
    result = strategy.run(prices=price_data, model=model)
    context = RunContext(
        run_id="readonly_guard",
        timestamp=datetime(2026, 8, 10),
    )
    metrics = AnalyticsLayer().compute(result, model, context)
    workbook = ExcelPresenter().render(result, metrics, model, output_dir=tmp_path)

    assert workbook.exists()
    _assert_price_data_equal(price_data, snapshot)


def test_adm_220_run_length_sweep_assembles_exactly_ten_times(basic_model):
    model = replace(
        basic_model,
        possession_tickers=[TickerConfig(ticker="SPY", source="YF")],
    )
    market_data = make_market_data(default_price_map())
    runs = []
    for lengths in combinations(range(1, 13), 3):
        assert model.taa_config is not None
        taa_config = replace(
            model.taa_config,
            default_lbp=LbpConfig(
                lengths=list(lengths),
                units=["M", "M", "M"],
                weights=[34, 33, 33],
            ),
        )
        runs.append(
            replace(
                model,
                taa_config=taa_config,
                warmup_days=(max(lengths) + 1) * 31,
            )
        )
    assert len(runs) == 220

    with patch.object(
        market_data,
        "_build_price_matrix",
        wraps=market_data._build_price_matrix,
    ) as assemble:
        for run in runs:
            market_data.fetch(run)

    assert assemble.call_count == 10


def test_tdm_72_run_role_and_length_sweep_assembles_every_time(basic_model):
    possession_variants = [
        [],
        [TickerConfig(ticker="SPY", source="YF")],
    ]
    defensive_variants = [
        [TickerConfig(ticker="BIL", source="YF")],
        [basic_model.risk_free_ticker],
        [TickerConfig(ticker="BIL", source="YF"), basic_model.risk_free_ticker],
    ]
    runs = []
    for possession in possession_variants:
        for defensive in defensive_variants:
            for length in range(1, 13):
                assert basic_model.taa_config is not None
                taa_config = replace(
                    basic_model.taa_config,
                    default_lbp=LbpConfig(
                        lengths=[length],
                        units=["M"],
                        weights=[100],
                    ),
                )
                runs.append(
                    replace(
                        basic_model,
                        possession_tickers=possession,
                        defensive_tickers=defensive,
                        taa_config=taa_config,
                        warmup_days=(length + 1) * 31,
                    )
                )
    assert len(runs) == 72
    market_data = make_market_data(default_price_map())

    with patch.object(
        market_data,
        "_build_price_matrix",
        wraps=market_data._build_price_matrix,
    ) as assemble:
        for run in runs:
            market_data.fetch(run)

    assert assemble.call_count == 72


# ---------------------------------------------------------------------------
# Canonical trading calendar for daily-unit LBP
# ---------------------------------------------------------------------------


def _calendar_test_model(
    *,
    unit: str = "D",
    offensive: TickerConfig | None = None,
    benchmark: TickerConfig | None = None,
) -> Model:
    length = 30 if unit == "D" else 1
    return Model(
        name=f"calendar-{unit}",
        description="calendar test",
        strategy="XDM",
        offensive_tickers=[offensive or TickerConfig(ticker="ASSET", source="YF")],
        defensive_tickers=[],
        risk_free_ticker=TickerConfig(ticker="RF", source="CSV"),
        benchmark_ticker=benchmark or TickerConfig(ticker="BM", source="CSV"),
        inflation_ticker=TickerConfig(ticker="CPI", source="CSV"),
        trading_frequency="W-FRI" if unit == "W" else "ME",
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(
                lengths=[length], units=[unit], weights=[100], weighting="PERF"
            )
        ),
        warmup_days=62,
        start_date=date(2020, 2, 1),
        end_date=date(2020, 3, 31),
        off_calendar_sources=["YF|GC=F"],
    )


def _calendar_price_map() -> dict[str, pd.DataFrame]:
    clean = pd.bdate_range("2019-11-01", "2020-03-31")
    dirty = clean.union(pd.DatetimeIndex(["2020-02-01"]))

    def frame(ticker: str, index: pd.DatetimeIndex) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "adj_close": np.arange(len(index), dtype=float) + 100.0,
                "ticker": ticker,
            },
            index=index,
        )

    return {
        "ASSET": frame("GC=F", dirty),
        "BM": frame("BM", clean),
        "RF": frame("RF", clean),
        "CPI": frame("CPI", clean),
    }


class TestCanonicalTradingCalendar:
    def test_source_qualified_chain_matching_and_primary_detection(self):
        yf_segment = TickerConfig(ticker="GC=F", source="YF")
        other_segment = TickerConfig(ticker="GC=F", source="CSV")
        same_symbol_chain = TickerConfig(
            ticker="GLD",
            source="CSV",
            backfill=TickerConfig(ticker="GLD", source="YF"),
        )
        exclusions = {"YF|GC=F", "YF|GLD"}

        assert _chain_is_off_calendar(yf_segment, exclusions)
        assert not _chain_is_off_calendar(other_segment, exclusions)
        assert _chain_is_off_calendar(same_symbol_chain, exclusions)

    def test_off_calendar_definer_uses_safe_benchmark_fallback(self):
        dirty = TickerConfig(
            ticker="ASSET",
            source="CSV",
            backfill=TickerConfig(ticker="GC=F", source="YF"),
        )
        model = _calendar_test_model(offensive=dirty)
        clean = pd.bdate_range("2020-01-27", "2020-02-07")
        full = clean.union(pd.DatetimeIndex(["2020-02-01"]))
        native = {"ASSET": full, "BM": clean}

        result = _build_trading_calendar(full, native, model)

        assert result.equals(clean)

    @pytest.mark.parametrize("unit", ["D", "W"])
    @pytest.mark.parametrize("benchmark_is_definer", [True, False])
    def test_calendar_dependent_lbp_with_unsafe_benchmark_fails_fast(
        self, benchmark_is_definer, unit
    ):
        dirty = TickerConfig(
            ticker="ASSET",
            source="CSV",
            backfill=TickerConfig(ticker="GC=F", source="YF"),
        )
        benchmark = (
            TickerConfig(ticker=dirty.ticker, source="CSV")
            if benchmark_is_definer
            else TickerConfig(
                ticker="BM",
                source="CSV",
                backfill=TickerConfig(ticker="GC=F", source="YF"),
            )
        )
        model = _calendar_test_model(unit=unit, offensive=dirty, benchmark=benchmark)
        index = pd.bdate_range("2020-01-27", "2020-02-07")
        native = {dirty.ticker: index, benchmark.ticker: index}

        with pytest.raises(TradingCalendarError, match="no clean trading calendar"):
            _build_trading_calendar(index, native, model)

    @pytest.mark.parametrize("strategy", ["ASSET", "PORTFOLIO"])
    def test_non_taa_without_native_calendar_returns_full_index(self, strategy):
        model = _calendar_test_model()
        model = replace(model, strategy=strategy, taa_config=None, indicators=[])
        full = pd.DatetimeIndex(["2020-01-31", "2020-02-01"])

        result = _build_trading_calendar(full, {}, model)

        assert result.equals(full)

    def test_monthly_without_native_calendar_returns_full_index(self):
        model = _calendar_test_model(unit="M")
        full = pd.DatetimeIndex(["2020-01-31", "2020-02-01"])

        result = _build_trading_calendar(full, {}, model)

        assert result.equals(full)

    def test_clean_daily_model_is_no_op_and_contract_is_valid(self):
        model = _calendar_test_model()
        full = pd.bdate_range("2020-01-27", "2020-02-07")

        result = _build_trading_calendar(full, {"ASSET": full}, model)

        assert isinstance(result, pd.DatetimeIndex)
        assert result.equals(full)
        assert result.is_monotonic_increasing
        assert result.is_unique
        assert result.difference(full).empty

    def test_non_daily_without_safe_calendar_returns_full_index(self):
        dirty = TickerConfig(
            ticker="ASSET",
            source="CSV",
            backfill=TickerConfig(ticker="GC=F", source="YF"),
        )
        unsafe_benchmark = TickerConfig(
            ticker="BM",
            source="CSV",
            backfill=TickerConfig(ticker="GC=F", source="YF"),
        )
        model = _calendar_test_model(
            unit="M", offensive=dirty, benchmark=unsafe_benchmark
        )
        full = pd.bdate_range("2020-01-27", "2020-02-07").union(
            pd.DatetimeIndex(["2020-02-01"])
        )
        native = {dirty.ticker: full, unsafe_benchmark.ticker: full}

        result = _build_trading_calendar(full, native, model)

        assert result.equals(full)

    def test_non_daily_with_clean_definer_uses_strict_calendar_subset(self):
        model = _calendar_test_model(unit="M")
        clean = pd.bdate_range("2020-01-27", "2020-02-07")
        full = clean.union(pd.DatetimeIndex(["2020-02-01"]))

        result = _build_trading_calendar(full, {"ASSET": clean}, model)

        assert result.equals(clean)
        assert not (result.dayofweek >= 5).any()
        assert len(result) < len(full)

    def test_exclusion_list_is_cache_key_determinant(self):
        model = _calendar_test_model()
        changed = replace(model, off_calendar_sources=["FRED|DTB3"])

        assert _pricedata_key(model) != _pricedata_key(changed)

    @pytest.mark.parametrize("calendar_unit", ["D", "W"])
    @pytest.mark.parametrize("dependent_first", [True, False])
    def test_equal_warmup_calendar_gate_is_cache_key_determinant(
        self, calendar_unit, dependent_first
    ):
        dirty = TickerConfig(
            ticker="ASSET",
            source="CSV",
            backfill=TickerConfig(ticker="GC=F", source="YF"),
        )
        dependent = _calendar_test_model(unit=calendar_unit, offensive=dirty)
        monthly = _calendar_test_model(unit="M", offensive=dirty)
        assert dependent.warmup_days == monthly.warmup_days == 62
        assert _pricedata_key(dependent) != _pricedata_key(monthly)

        market_data = make_market_data(_calendar_price_map())
        first_model, second_model = (
            (dependent, monthly) if dependent_first else (monthly, dependent)
        )
        first = market_data.fetch(first_model)
        second = market_data.fetch(second_model)
        by_name = {first_model.name: first, second_model.name: second}

        assert first is not second
        expected = pd.bdate_range("2019-12-01", "2020-03-31")
        assert by_name[dependent.name].trading_calendar.equals(expected)
        assert by_name[monthly.name].trading_calendar.equals(expected)
        assert by_name[monthly.name].trading_calendar.equals(
            by_name[dependent.name].trading_calendar
        )
        assert pd.Timestamp("2020-02-01") not in by_name[monthly.name].trading_calendar
        assert (
            pd.Timestamp("2020-02-01") not in by_name[dependent.name].trading_calendar
        )

    @pytest.mark.parametrize("calendar_unit", ["D", "W"])
    @pytest.mark.parametrize("dependent_first", [True, False])
    def test_unsafe_calendar_cache_preserves_dependent_error(
        self, calendar_unit, dependent_first
    ):
        dirty = TickerConfig(
            ticker="ASSET",
            source="CSV",
            backfill=TickerConfig(ticker="GC=F", source="YF"),
        )
        unsafe_benchmark = TickerConfig(
            ticker="BM",
            source="CSV",
            backfill=TickerConfig(ticker="GC=F", source="YF"),
        )
        dependent = _calendar_test_model(
            unit=calendar_unit, offensive=dirty, benchmark=unsafe_benchmark
        )
        monthly = _calendar_test_model(
            unit="M", offensive=dirty, benchmark=unsafe_benchmark
        )
        assert _pricedata_key(dependent) != _pricedata_key(monthly)

        market_data = make_market_data(_calendar_price_map())
        models = (dependent, monthly) if dependent_first else (monthly, dependent)
        monthly_result = None
        for model in models:
            if model is dependent:
                with pytest.raises(
                    TradingCalendarError, match="no clean trading calendar"
                ):
                    market_data.fetch(model)
            else:
                monthly_result = market_data.fetch(model)

        assert monthly_result is not None
        assert monthly_result.trading_calendar.equals(monthly_result.prices.index)


@pytest.mark.parametrize("cadence", ["D", "B", "W-TUE"])
def test_period_loss_screen_cannot_reuse_unsafe_calendar(cadence):
    model = replace(
        _calendar_test_model(unit="M"),
        trading_frequency=cadence,
        off_calendar_sources=["YF|ASSET", "CSV|BM"],
    )
    market = make_market_data(_calendar_price_map())
    market.fetch(model)
    with pytest.raises(TradingCalendarError, match="no clean trading calendar"):
        market.fetch(replace(model, period_loss_threshold=10))


def test_calendar_cache_shared_across_threshold_values():
    model = replace(
        _calendar_test_model(unit="M"),
        trading_frequency="W-FRI",
        period_loss_threshold=5,
    )
    market = make_market_data(_calendar_price_map())
    assert market.fetch(model) is market.fetch(replace(model, period_loss_threshold=10))
    monthly = replace(model, trading_frequency="ME")
    assert _pricedata_key(monthly) == _pricedata_key(
        replace(monthly, period_loss_threshold=None)
    )
    assert _pricedata_key(monthly) != _pricedata_key(
        replace(monthly, period_loss_threshold=None, warmup_days=4)
    )
