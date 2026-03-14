"""
tests/market_data/test_market_data.py

Unit tests for tassall.market_data.market_data.MarketData.

MarketData orchestrates fetching, windowing, availability masking, and
PriceData assembly. Tests use a stub Fetcher that returns synthetic data
— no network calls, no disk I/O.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pandas as pd
import pytest

from tassall.contracts import Model, PriceData, TickerConfig
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.market_data import MarketData
from tassall.market_data.sources.base_source import BaseSource
from tests.conftest import make_daily_prices, basic_model


# ---------------------------------------------------------------------------
# Stub Fetcher
# ---------------------------------------------------------------------------

def make_stub_fetcher(price_map: dict[str, pd.DataFrame]) -> Fetcher:
    """
    Return a Fetcher mock whose fetch() returns the DataFrame from price_map
    keyed by TickerConfig.ticker.
    """
    fetcher = MagicMock(spec=Fetcher)
    fetcher.fetch.side_effect = lambda tc: price_map[tc.ticker]
    return fetcher


def default_price_map() -> dict[str, pd.DataFrame]:
    """
    Provide a default set of synthetic price series covering a wide date range
    so that windowing tests have data to cut into.
    """
    tickers = ["SPY", "IEF", "BIL", "TB3MS"]
    return {
        t: make_daily_prices(t, "2010-01-04", "2024-12-31", start_price=100.0)
        for t in tickers
    }


def make_market_data(price_map: dict[str, pd.DataFrame], registry: dict | None = None) -> MarketData:
    """Build a MarketData instance with a stub fetcher and optional registry."""
    fetcher = make_stub_fetcher(price_map)
    return MarketData(fetcher=fetcher, registry=registry or {})


# ---------------------------------------------------------------------------
# PriceData is returned with expected shape
# ---------------------------------------------------------------------------

class TestFetchReturnsValidPriceData:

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
        assert result.availability.dtypes.apply(lambda d: d == bool).all()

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
        expected = {"SPY", "IEF", "BIL", "TB3MS"}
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
        assert nan_date in ief_avail.index.strftime("%Y-%m-%d").tolist(), \
            "NaN injection date not present in windowed result"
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
            warmup_periods=3,
            indicators=["LBP"],
            lbp_lengths=[3],
            lbp_units=["months"],
            lbp_weights=[1],
            lbp_weighting="PERF",
            start_date=date(2017, 1, 1),
            end_date=date(2020, 12, 31),
            start_balance=10_000.0,
            risk_free_ticker=TickerConfig(ticker="TB3MS", source="FRED"),
            benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
            source="YFinance",
            output_path="outputs/",
            timestamp_format="%Y%m%d_%H%M%S",
        )

        prices = {
            t: make_daily_prices(t, "2014-01-02", "2021-12-31")
            for t in ["SPY", "BIL", "TB3MS"]
        }
        result = make_market_data(prices).fetch(model)

        spy_avail = result.availability["SPY"]
        before_valid_from = spy_avail[spy_avail.index < pd.Timestamp("2018-01-01")]
        assert not before_valid_from.any(), "SPY should be unavailable before valid_from"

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
            warmup_periods=3,
            indicators=["LBP"],
            lbp_lengths=[3],
            lbp_units=["months"],
            lbp_weights=[1],
            lbp_weighting="PERF",
            start_date=date(2015, 1, 1),
            end_date=date(2020, 12, 31),
            start_balance=10_000.0,
            risk_free_ticker=TickerConfig(ticker="TB3MS", source="FRED"),
            benchmark_ticker=TickerConfig(ticker="VFINX", source="YF"),
            source="YFinance",
            output_path="outputs/",
            timestamp_format="%Y%m%d_%H%M%S",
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
            assert ticker in result.source_frequencies, \
                f"Ticker '{ticker}' missing from source_frequencies"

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

        registry = {"YF": daily_source, "FRED": daily_source}
        result = make_market_data(default_price_map(), registry=registry).fetch(basic_model)

        assert result.source_frequencies["SPY"] == "D"
        assert result.source_frequencies["IEF"] == "D"

    def test_monthly_source_recorded_as_ME(self, basic_model):
        """A source with source_frequency='ME' must produce 'ME' entries."""
        monthly_source = MagicMock(spec=BaseSource)
        monthly_source.source_frequency = "ME"

        daily_source = MagicMock(spec=BaseSource)
        daily_source.source_frequency = "D"

        # basic_model: SPY/IEF/BIL on YF (daily), TB3MS on FRED (daily)
        # Override FRED to be monthly for this test
        registry = {"YF": daily_source, "FRED": monthly_source}
        result = make_market_data(default_price_map(), registry=registry).fetch(basic_model)

        assert result.source_frequencies["TB3MS"] == "ME"
        assert result.source_frequencies["SPY"] == "D"

    def test_mixed_frequencies_recorded_correctly(self):
        """
        A model with both daily and monthly sources must record each
        ticker's frequency independently.
        """
        monthly_source = MagicMock(spec=BaseSource)
        monthly_source.source_frequency = "ME"

        daily_source = MagicMock(spec=BaseSource)
        daily_source.source_frequency = "D"

        registry = {"PV": monthly_source, "YF": daily_source}

        price_map = {
            "SPY":  make_daily_prices("SPY",  "2010-01-04", "2023-12-31"),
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