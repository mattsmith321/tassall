"""
test_buy_and_hold.py — Unit tests for the buy-and-hold strategy family.

Tests use synthetic price data only — no live data fetched.

## Test classes

  TestRegistry / TestPortfolioRegistry — ASSET/PORTFOLIO keys registered
  TestStructure / TestPortfolioStructure — run() return type, weights, stubs
  TestBehavior          — flat prices, rising prices, single period, ticker selection
  TestPortfolioBehavior — rebalance frequencies (ME/QE/YE/none), drift, sums
  TestUnifiedDataFramesIncludeTradedTickers — the GSG missing-tab regression
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    BacktestResult,
    Model,
    PortfolioConfig,
    PriceData,
    TickerConfig,
)
from tassall.simulation.simulation import SimulationLayer
from tassall.strategies import STRATEGY_REGISTRY
from tassall.strategies.buy_and_hold import (
    BuyAndHoldAsset,
    BuyAndHoldPortfolio,
    _portfolio_weight_rows,
    _rebalance_schedule,
)

# ===========================================================================
# Shared helpers
# ===========================================================================


def _make_model(
    ticker: str = "VFINX",
    start_date: date = date(2003, 1, 1),
    end_date: date = date(2003, 12, 31),
    start_balance: float = 10_000.0,
    trading_frequency: str = "ME",
) -> Model:
    return Model(
        name="VFINX-TEST",
        description="test",
        strategy="ASSET",
        start_date=start_date,
        end_date=end_date,
        start_balance=start_balance,
        trading_frequency=trading_frequency,
        tickers=[TickerConfig(ticker=ticker, source="PV")],
        defensive_tickers=[],
        risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
        benchmark_ticker=TickerConfig(ticker=ticker, source="PV"),
        num_assets=1,
    )


def _make_prices(
    tickers: list[str],
    start: str,
    periods: int,
    values: dict[str, list[float]] | None = None,
) -> PriceData:
    daily_index = pd.date_range(start=start, periods=periods, freq="D")
    if values is None:
        price_data = {t: [100.0] * periods for t in tickers}
    else:
        price_data = values
    prices_df = pd.DataFrame(price_data, index=daily_index, dtype=float)
    returns_df = prices_df.pct_change(1)
    availability_df = pd.DataFrame(True, index=daily_index, columns=tickers)
    return PriceData(
        prices=prices_df,
        returns=returns_df,
        availability=availability_df,
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=tickers,
        source_frequencies={t: "D" for t in tickers},
    )


def _make_strategy() -> BuyAndHoldAsset:
    return BuyAndHoldAsset(simulation_layer=SimulationLayer())


# ===========================================================================
# TestRegistry
# ===========================================================================


class TestRegistry:
    def test_asset_in_registry(self):
        assert "ASSET" in STRATEGY_REGISTRY

    def test_asset_maps_to_buy_and_hold(self):
        assert STRATEGY_REGISTRY["ASSET"] is BuyAndHoldAsset


# ===========================================================================
# TestStructure
# ===========================================================================


class TestStructure:
    def setup_method(self):
        self.model = _make_model()
        self.prices = _make_prices(["VFINX", "CASH"], start="2003-01-01", periods=365)
        self.strategy = _make_strategy()
        self.result = self.strategy.run(prices=self.prices, model=self.model)

    def test_returns_backtest_result(self):
        assert isinstance(self.result, BacktestResult)

    def test_portfolio_value_nonempty(self):
        assert len(self.result.portfolio_value) > 0

    def test_period_returns_same_index(self):
        assert self.result.period_returns.index.equals(
            self.result.portfolio_value.index
        )

    def test_weights_single_column(self):
        assert self.result.allocations.rebalance_due is None
        assert self.result.allocations.closing_weights is None
        assert list(self.result.allocations.weights.columns) == ["VFINX"]

    def test_weights_all_one(self):
        assert np.allclose(self.result.allocations.weights["VFINX"].values, 1.0)

    def test_weights_no_nan(self):
        assert not self.result.allocations.weights.isna().any().any()

    def test_possession_all_offensive(self):
        assert (self.result.allocations.possession == "offensive").all()

    def test_indicator_data_empty(self):
        assert self.result.indicator_data.by_universe == {}

    def test_signal_data_present(self):
        assert self.result.signal_data is not None

    def test_decision_data_present(self):
        assert self.result.decision_data is not None

    def test_universe_asset_stubs_are_empty(self):
        assert self.result.decision_data.universe_assets == {}
        assert self.result.allocations.chosen_universe_assets == {}
        assert "offensive" not in self.result.period_returns_df.columns
        assert "defensive" not in self.result.period_returns_df.columns


# ===========================================================================
# TestBehavior
# ===========================================================================


class TestBehavior:
    def test_flat_prices_zero_returns(self):
        model = _make_model()
        prices = _make_prices(["VFINX", "CASH"], start="2003-01-01", periods=365)
        strategy = _make_strategy()
        result = strategy.run(prices=prices, model=model)
        # Flat prices → all period returns are 0 (except possibly first period)
        assert np.allclose(result.period_returns.values, 0.0, atol=1e-10)

    def test_flat_prices_portfolio_stays_at_start_balance(self):
        model = _make_model(start_balance=10_000.0)
        prices = _make_prices(["VFINX", "CASH"], start="2003-01-01", periods=365)
        strategy = _make_strategy()
        result = strategy.run(prices=prices, model=model)
        assert np.allclose(result.portfolio_value.values, 10_000.0, atol=1e-6)

    def test_rising_prices_positive_portfolio_growth(self):
        model = _make_model(
            start_date=date(2003, 1, 1),
            end_date=date(2012, 12, 31),
            start_balance=10_000.0,
        )
        # Start prices one month before model start so pct_change has a prior value
        n = 3683  # ~10 years + 1 month daily
        daily_index = pd.date_range(start="2002-12-01", periods=n, freq="D")
        # Steadily rising prices: 1% per month ≈ ~0.033% per day compounded
        prices_arr = [100.0 * (1.0003302) ** i for i in range(n)]
        prices_df = pd.DataFrame(
            {"VFINX": prices_arr, "CASH": [100.0] * n}, index=daily_index
        )
        returns_df = prices_df.pct_change(1)
        prices = PriceData(
            prices=prices_df,
            returns=returns_df,
            availability=pd.DataFrame(
                True, index=daily_index, columns=["VFINX", "CASH"]
            ),
            date_range=(daily_index[0].date(), daily_index[-1].date()),
            tickers=["VFINX", "CASH"],
            source_frequencies={"VFINX": "D", "CASH": "D"},
        )
        strategy = _make_strategy()
        result = strategy.run(prices=prices, model=model)
        assert result.portfolio_value.iloc[-1] > 10_000.0

    def test_single_period_backtest(self):
        model = _make_model(
            start_date=date(2003, 1, 1),
            end_date=date(2003, 1, 31),
        )
        prices = _make_prices(["VFINX", "CASH"], start="2003-01-01", periods=31)
        result = _make_strategy().run(prices=prices, model=model)
        assert len(result.portfolio_value) == 1

    def test_correct_ticker_used(self):
        model = _make_model(ticker="CASH")
        prices = _make_prices(["CASH"], start="2003-01-01", periods=365)
        strategy = _make_strategy()
        result = strategy.run(prices=prices, model=model)
        assert list(result.allocations.weights.columns) == ["CASH"]

    def test_unused_layers_accepted(self):
        # _build_strategy() passes all five layers; BuyAndHoldAsset must accept them
        strategy = BuyAndHoldAsset(
            simulation_layer=SimulationLayer(),
            indicator_layer=object(),
            signal_layer=object(),
            decision_layer=object(),
            allocation_layer=object(),
        )
        assert strategy.simulation_layer is not None


# ===========================================================================
# Portfolio helpers
# ===========================================================================


def _make_portfolio_model(
    tickers: list[str] | None = None,
    weights: list[int] | None = None,
    trading_frequency: str = "ME",
    rebalance_frequency: str = "ME",
    start_date: date = date(2003, 1, 1),
    end_date: date = date(2003, 12, 31),
    start_balance: float = 10_000.0,
) -> Model:
    tickers = tickers or ["A", "B", "CASH"]
    weights = weights or [50, 30, 20]
    return Model(
        name="PORTFOLIO-TEST",
        description="test",
        strategy="PORTFOLIO",
        start_date=start_date,
        end_date=end_date,
        start_balance=start_balance,
        trading_frequency=trading_frequency,
        tickers=[TickerConfig(t, source="PV") for t in tickers],
        defensive_tickers=[],
        risk_free_ticker=TickerConfig("CASH", source="PV"),
        benchmark_ticker=TickerConfig("A", source="PV"),
        num_assets=len(tickers),
        portfolio_config=PortfolioConfig(
            weights=weights, rebalance_frequency=rebalance_frequency
        ),
    )


def _make_portfolio_strategy() -> BuyAndHoldPortfolio:
    return BuyAndHoldPortfolio(simulation_layer=SimulationLayer())


# ===========================================================================
# TestPortfolioRegistry
# ===========================================================================


class TestPortfolioRegistry:
    def test_portfolio_in_registry(self):
        assert "PORTFOLIO" in STRATEGY_REGISTRY

    def test_portfolio_maps_to_buy_and_hold_portfolio(self):
        assert STRATEGY_REGISTRY["PORTFOLIO"] is BuyAndHoldPortfolio


# ===========================================================================
# TestPortfolioStructure
# ===========================================================================


class TestPortfolioStructure:
    def setup_method(self):
        self.model = _make_portfolio_model()
        self.prices = _make_prices(["A", "B", "CASH"], start="2003-01-01", periods=365)
        self.strategy = _make_portfolio_strategy()
        self.result = self.strategy.run(prices=self.prices, model=self.model)

    def test_returns_backtest_result(self):
        assert isinstance(self.result, BacktestResult)

    def test_weights_has_three_columns(self):
        assert self.result.allocations.weights.shape[1] == 3

    def test_weight_values_match_target_fractions(self):
        w = self.result.allocations.weights
        assert np.allclose(w["A"].values, 0.5)
        assert np.allclose(w["B"].values, 0.3)
        assert np.allclose(w["CASH"].values, 0.2)

    def test_weights_sum_to_one_per_row(self):
        row_sums = self.result.allocations.weights.sum(axis=1)
        assert np.allclose(row_sums.values, 1.0)

    def test_weights_no_nan(self):
        assert not self.result.allocations.weights.isna().any().any()

    def test_possession_all_offensive(self):
        assert (self.result.allocations.possession == "offensive").all()

    def test_indicator_data_empty(self):
        assert self.result.indicator_data.by_universe == {}

    def test_universe_asset_stubs_are_empty(self):
        assert self.result.decision_data.universe_assets == {}
        assert self.result.allocations.chosen_universe_assets == {}
        assert "offensive" not in self.result.period_returns_df.columns
        assert "defensive" not in self.result.period_returns_df.columns


# ===========================================================================
# TestPortfolioBehavior
# ===========================================================================


class TestPortfolioBehavior:
    def test_flat_prices_portfolio_stays_at_start_balance(self):
        model = _make_portfolio_model(start_balance=10_000.0)
        prices = _make_prices(["A", "B", "CASH"], start="2003-01-01", periods=365)
        result = _make_portfolio_strategy().run(prices=prices, model=model)
        assert np.allclose(result.portfolio_value.values, 10_000.0, atol=1e-6)

    def test_equal_weight_flat_equivalent_to_any_weight(self):
        """With identical flat prices, weights don't affect the outcome."""
        model_a = _make_portfolio_model(weights=[50, 30, 20])
        model_b = _make_portfolio_model(weights=[33, 33, 34])
        prices = _make_prices(["A", "B", "CASH"], start="2003-01-01", periods=365)
        result_a = _make_portfolio_strategy().run(prices=prices, model=model_a)
        result_b = _make_portfolio_strategy().run(prices=prices, model=model_b)
        assert np.allclose(
            result_a.portfolio_value.values, result_b.portfolio_value.values
        )

    def test_weights_sum_to_one_every_period(self):
        model = _make_portfolio_model()
        prices = _make_prices(["A", "B", "CASH"], start="2003-01-01", periods=365)
        result = _make_portfolio_strategy().run(prices=prices, model=model)
        row_sums = result.allocations.weights.sum(axis=1)
        assert np.allclose(row_sums.values, 1.0)

    def test_monthly_rebalance_resets_weights_each_period(self):
        model = _make_portfolio_model(rebalance_frequency="ME")
        prices = _make_prices(["A", "B", "CASH"], start="2003-01-01", periods=365)
        result = _make_portfolio_strategy().run(prices=prices, model=model)
        assert np.allclose(result.allocations.weights.iloc[0].values, [0.5, 0.3, 0.2])
        assert np.allclose(result.allocations.weights.iloc[-1].values, [0.5, 0.3, 0.2])

    def test_quarterly_rebalance_carries_weights_forward(self):
        model = _make_portfolio_model(
            trading_frequency="ME",
            rebalance_frequency="QE",
        )
        prices = _make_prices(["A", "B", "CASH"], start="2003-01-01", periods=400)
        result = _make_portfolio_strategy().run(prices=prices, model=model)
        assert not result.allocations.weights.isna().any().any()
        row_sums = result.allocations.weights.sum(axis=1)
        assert np.allclose(row_sums.values, 1.0)

    def test_annual_rebalance_differs_from_monthly(self):
        """Annual rebalance produces different weights mid-year than monthly."""
        n = 730
        daily_index = pd.date_range(start="2003-01-01", periods=n, freq="D")
        prices_a = [100.0 * (1.002**i) for i in range(n)]
        prices_b = [100.0 * (1.0003**i) for i in range(n)]
        prices_df = pd.DataFrame(
            {"A": prices_a, "B": prices_b, "CASH": [100.0] * n},
            index=daily_index,
        )
        prices = PriceData(
            prices=prices_df,
            returns=prices_df.pct_change(1),
            availability=pd.DataFrame(
                True, index=daily_index, columns=["A", "B", "CASH"]
            ),
            date_range=(daily_index[0].date(), daily_index[-1].date()),
            tickers=["A", "B", "CASH"],
            source_frequencies={"A": "D", "B": "D", "CASH": "D"},
        )
        model_monthly = _make_portfolio_model(
            tickers=["A", "B"],
            weights=[50, 50],
            trading_frequency="ME",
            rebalance_frequency="ME",
            start_date=date(2003, 1, 1),
            end_date=date(2004, 12, 31),
        )
        model_annual = _make_portfolio_model(
            tickers=["A", "B"],
            weights=[50, 50],
            trading_frequency="ME",
            rebalance_frequency="YE",
            start_date=date(2003, 1, 1),
            end_date=date(2004, 12, 31),
        )
        strat = _make_portfolio_strategy()
        result_monthly = strat.run(prices=prices, model=model_monthly)
        result_annual = strat.run(prices=prices, model=model_annual)

        assert np.allclose(result_monthly.allocations.weights["A"].values, 0.5)

        mid_year_weights_a = result_annual.allocations.weights["A"].iloc[6]
        assert mid_year_weights_a > 0.5, (
            f"Expected A weight > 0.5 mid-year with annual rebalance, "
            f"got {mid_year_weights_a:.4f}"
        )

    def test_no_rebalance_weights_drift_monotonically(self):
        """With rebalance_frequency='none', weights drift throughout."""
        n = 730
        daily_index = pd.date_range(start="2003-01-01", periods=n, freq="D")
        prices_a = [100.0 * (1.001**i) for i in range(n)]
        prices_b = [100.0] * n
        prices_df = pd.DataFrame(
            {"A": prices_a, "B": prices_b, "CASH": [100.0] * n},
            index=daily_index,
        )
        prices = PriceData(
            prices=prices_df,
            returns=prices_df.pct_change(1),
            availability=pd.DataFrame(
                True, index=daily_index, columns=["A", "B", "CASH"]
            ),
            date_range=(daily_index[0].date(), daily_index[-1].date()),
            tickers=["A", "B", "CASH"],
            source_frequencies={"A": "D", "B": "D", "CASH": "D"},
        )
        model = _make_portfolio_model(
            tickers=["A", "B"],
            weights=[50, 50],
            trading_frequency="ME",
            rebalance_frequency="none",
            start_date=date(2003, 1, 1),
            end_date=date(2004, 12, 31),
        )
        result = _make_portfolio_strategy().run(prices=prices, model=model)

        weights_a = result.allocations.weights["A"].values
        assert np.isclose(weights_a[0], 0.5), (
            "First period must start at target weights even with no rebalancing"
        )
        assert weights_a[-1] > weights_a[0], (
            f"Expected A weight to grow with no rebalancing, "
            f"got start={weights_a[0]:.4f}, end={weights_a[-1]:.4f}"
        )

    def test_weights_sum_to_one_all_rebalance_frequencies(self):
        """Weights must sum to 1.0 every period regardless of rebalance frequency."""
        n = 1100
        daily_index = pd.date_range(start="2003-01-01", periods=n, freq="D")
        prices_df = pd.DataFrame(
            {
                "A": [100.0 * (1.001**i) for i in range(n)],
                "B": [100.0 * (1.0005**i) for i in range(n)],
                "CASH": [100.0] * n,
            },
            index=daily_index,
        )
        prices = PriceData(
            prices=prices_df,
            returns=prices_df.pct_change(1),
            availability=pd.DataFrame(
                True, index=daily_index, columns=["A", "B", "CASH"]
            ),
            date_range=(daily_index[0].date(), daily_index[-1].date()),
            tickers=["A", "B", "CASH"],
            source_frequencies={"A": "D", "B": "D", "CASH": "D"},
        )
        for rebal_freq in ["ME", "QE", "YE", "none"]:
            model = _make_portfolio_model(
                tickers=["A", "B"],
                weights=[60, 40],
                trading_frequency="ME",
                rebalance_frequency=rebal_freq,
                start_date=date(2003, 1, 1),
                end_date=date(2005, 12, 31),
            )
            result = _make_portfolio_strategy().run(prices=prices, model=model)
            row_sums = result.allocations.weights.sum(axis=1)
            assert np.allclose(row_sums.values, 1.0, atol=1e-10), (
                f"Weights don't sum to 1.0 for rebalance_frequency={rebal_freq!r}"
            )

    def test_unused_layers_accepted(self):
        strategy = BuyAndHoldPortfolio(
            simulation_layer=SimulationLayer(),
            indicator_layer=object(),
            signal_layer=object(),
            decision_layer=object(),
            allocation_layer=object(),
        )
        assert strategy.simulation_layer is not None


class TestCompositePortfolioAvailability:
    @staticmethod
    def _model(rebalance_frequency: str = "none") -> Model:
        model = _make_portfolio_model(
            tickers=["MODEL-SLEEVE", "CORE"],
            weights=[50, 50],
            rebalance_frequency=rebalance_frequency,
            start_date=date(2003, 1, 1),
            end_date=date(2003, 4, 30),
        )
        model.tickers = [
            TickerConfig("MODEL-SLEEVE", source="MODEL"),
            TickerConfig("CORE", source="PV"),
        ]
        model.benchmark_ticker = TickerConfig("CORE", source="PV")
        return model

    @staticmethod
    def _prices() -> PriceData:
        index = pd.date_range("2002-12-01", "2003-04-30", freq="D")
        sleeve = pd.Series(100.0, index=index)
        core = pd.Series(100.0, index=index)
        core.loc["2003-02-01":] = 120.0
        frame = pd.DataFrame({"MODEL-SLEEVE": sleeve, "CORE": core})
        availability = frame.notna()
        availability.loc["2003-02-01":"2003-02-28", "MODEL-SLEEVE"] = False
        return PriceData(
            prices=frame,
            returns=frame.pct_change(),
            availability=availability,
            date_range=(index[0].date(), index[-1].date()),
            tickers=list(frame.columns),
            source_frequencies={"MODEL-SLEEVE": "ME", "CORE": "D"},
        )

    @pytest.mark.parametrize("rebalance_frequency", ["none", "YE"])
    def test_internal_gap_holds_cash_and_reenters_at_target(
        self, rebalance_frequency: str
    ) -> None:
        result = _make_portfolio_strategy().run(
            self._prices(), self._model(rebalance_frequency)
        )

        february = pd.Timestamp("2003-02-28")
        march = pd.Timestamp("2003-03-31")
        assert result.allocations.weights.loc[february].isna().all()
        assert result.period_returns.loc[february] == 0.0
        assert np.allclose(result.allocations.weights.loc[march].to_numpy(), [0.5, 0.5])
        assert february in result.period_returns.index

    def test_empty_requested_intersection_names_live_spans(self) -> None:
        model = self._model()
        prices = self._prices()
        prices.availability.loc[:, :] = False
        prices.availability.loc["2003-01-01":"2003-02-28", "MODEL-SLEEVE"] = True
        prices.availability.loc["2003-03-01":"2003-04-30", "CORE"] = True

        with pytest.raises(ValueError, match="MODEL-SLEEVE=.*CORE="):
            _make_portfolio_strategy().run(prices, model)

    def test_overlap_only_before_start_still_raises(self) -> None:
        model = self._model()
        prices = self._prices()
        prices.availability.loc[:, "MODEL-SLEEVE"] = False
        prices.availability.loc["2002-12-01":"2002-12-31", "MODEL-SLEEVE"] = True

        with pytest.raises(ValueError, match="requested window"):
            _make_portfolio_strategy().run(prices, model)


# ===========================================================================
# TestUnifiedDataFramesIncludeTradedTickers
#
# Regression (tassall gsg --excel-results): the traded ticker(s) live on
# Model.tickers, which _resolve_asset_tickers() did not include in its
# union — so a single-asset model whose ticker differed from the benchmark
# and risk-free tickers was missing entirely from period_returns_df and
# therefore from metrics.asset_metrics (no Excel tab).
# ===========================================================================


def _make_gap_prices() -> PriceData:
    """GSG-like setup: traded ticker's data starts partway through the
    simulation window (leading gap); benchmark and rf have full history.
    Prices start a month before the model window so the first period's
    rf pct_change is not NaN (mirrors the real fetch window's slack)."""
    daily_index = pd.date_range(start="2002-12-01", periods=396, freq="D")
    n = len(daily_index)
    gap = 150  # GSG data starts ~4 months into the model window
    gsg = [np.nan] * gap + [100.0 * (1.001**i) for i in range(n - gap)]
    vfinx = [100.0 * (1.0005**i) for i in range(n)]
    cash = [100.0] * n
    prices_df = pd.DataFrame(
        {"GSG": gsg, "VFINX": vfinx, "CASH": cash}, index=daily_index, dtype=float
    )
    availability = prices_df.notna()
    return PriceData(
        prices=prices_df,
        returns=prices_df.pct_change(1),
        availability=availability,
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=["GSG", "VFINX", "CASH"],
        source_frequencies={"GSG": "D", "VFINX": "D", "CASH": "D"},
    )


class TestUnifiedDataFramesIncludeTradedTickers:
    def _run_asset(self) -> tuple[BacktestResult, Model]:
        model = Model(
            name="GSG",
            description="test",
            strategy="ASSET",
            start_date=date(2003, 1, 1),
            end_date=date(2003, 12, 31),
            trading_frequency="ME",
            tickers=[TickerConfig(ticker="GSG", source="YF")],
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            benchmark_ticker=TickerConfig(ticker="VFINX", source="YF"),
        )
        result = _make_strategy().run(prices=_make_gap_prices(), model=model)
        return result, model

    def test_traded_ticker_in_period_returns_df(self):
        result, _ = self._run_asset()
        assert "GSG" in result.period_returns_df.columns

    def test_leading_dead_zone_clipped_for_single_asset(self):
        """
        Effective-window bugfix (2026-07-19): with a single traded asset,
        the leading gap means the ENTIRE traded universe is dark — those
        periods are clipped, not zero-filled, and the shortfall is flagged.
        GSG data starts 2003-04-30 (150 days into the 2002-12-01 index).
        """
        result, _ = self._run_asset()
        assert result.portfolio_value.index[0].date() == date(2003, 4, 30)
        assert result.effective_start == date(2003, 4, 30)
        assert result.start_shortfall is True
        assert result.end_shortfall is False
        # No flat fabricated periods before the asset exists
        assert result.period_returns_df.index[0].date() == date(2003, 4, 30)

    def test_late_ticker_nans_preserved_when_portfolio_still_runs(self):
        """
        Late-join feature intact: when another traded asset has data, the
        window is NOT clipped and the late ticker's leading NaNs stay NaN
        in its per-asset column (Decision 7).
        """
        daily_index = pd.date_range(start="2002-12-01", periods=396, freq="D")
        n = len(daily_index)
        gap = 150
        late = [np.nan] * gap + [100.0 * (1.001**i) for i in range(n - gap)]
        prices_df = pd.DataFrame(
            {
                "A": [100.0 * (1.0005**i) for i in range(n)],
                "B": late,
                "CASH": [100.0] * n,
            },
            index=daily_index,
            dtype=float,
        )
        prices = PriceData(
            prices=prices_df.ffill(),
            returns=prices_df.ffill().pct_change(1),
            availability=prices_df.notna(),
            date_range=(daily_index[0].date(), daily_index[-1].date()),
            tickers=["A", "B", "CASH"],
            source_frequencies={"A": "D", "B": "D", "CASH": "D"},
        )
        model = _make_portfolio_model(tickers=["A", "B"], weights=[60, 40])
        result = _make_portfolio_strategy().run(prices=prices, model=model)
        assert result.start_shortfall is False
        assert [
            (s.ticker, s.role, s.periods) for s in result.leading_asset_shortfalls
        ] == [("B", None, 3)]
        assert result.portfolio_value.index[0].date() == date(2003, 1, 31)
        b_col = result.period_returns_df["B"]
        assert b_col.iloc[0:2].isna().all()  # gap months stay NaN
        assert b_col.dropna().shape[0] > 0  # real data after the gap

    def test_traded_ticker_gets_asset_metrics_entry(self):
        from datetime import datetime

        from tassall.analytics.analytics import AnalyticsLayer
        from tassall.contracts import RunContext

        result, model = self._run_asset()
        run_context = RunContext(run_id="GSG_Results_test", timestamp=datetime.now())
        metrics = AnalyticsLayer().compute(result, model, run_context)
        assert metrics.asset_metrics is not None
        assert "GSG" in metrics.asset_metrics

    def test_portfolio_tickers_in_period_returns_df(self):
        """Same fix path for PORTFOLIO — Model.tickers is the traded list."""
        daily_index = pd.date_range(start="2003-01-01", periods=365, freq="D")
        n = len(daily_index)
        prices_df = pd.DataFrame(
            {
                "A": [100.0 * (1.001**i) for i in range(n)],
                "B": [100.0] * n,
                "CASH": [100.0] * n,
            },
            index=daily_index,
            dtype=float,
        )
        prices = PriceData(
            prices=prices_df,
            returns=prices_df.pct_change(1),
            availability=pd.DataFrame(
                True, index=daily_index, columns=["A", "B", "CASH"]
            ),
            date_range=(daily_index[0].date(), daily_index[-1].date()),
            tickers=["A", "B", "CASH"],
            source_frequencies={"A": "D", "B": "D", "CASH": "D"},
        )
        model = _make_portfolio_model(tickers=["A", "B"], weights=[60, 40])
        result = _make_portfolio_strategy().run(prices=prices, model=model)
        assert "A" in result.period_returns_df.columns
        assert "B" in result.period_returns_df.columns


@pytest.mark.parametrize(
    "cadence", ["D", "B", "W-MON", "W-TUE", "W-WED", "W-THU", "W-FRI", "ME"]
)
@pytest.mark.parametrize("rule", ["ME", "QE", "YE", "NoNe"])
def test_published_schedule_preserves_existing_labels(cadence, rule):
    index = pd.date_range("2023-12-01", "2024-02-29", freq=cadence)
    model = _make_portfolio_model(trading_frequency=cadence, rebalance_frequency=rule)
    schedule = _rebalance_schedule(index, model)
    extended = pd.date_range(index[0], periods=len(index) + 1, freq=cadence)
    expected = {index[0]}
    if rule != "NoNe":
        expected.update(extended.to_series().resample(rule).first().dropna())
    assert schedule.index.equals(extended)
    assert set(schedule.index[schedule]) == expected
    assert _rebalance_schedule(index[:0], model).empty


def test_closing_weights_span_rebalance_gap_and_missing_return():
    index = pd.date_range("2024-01-31", periods=7, freq="ME")
    returns = pd.DataFrame({"A": [1, 0, 1, 0, 0, np.nan, 1], "B": 0}, index=index)
    opens, closes = _portfolio_weight_rows(
        returns,
        ["A", "B"],
        [0.5, 0.5],
        {index[2]},
        pd.Series([True, True, True, False, True, True, True], index=index),
    )
    assert np.allclose(closes[0], opens[1])
    assert np.allclose(closes[1], [2 / 3, 1 / 3])
    assert np.allclose(opens[2], [0.5, 0.5]) and np.allclose(closes[2], closes[1])
    assert np.isnan([opens[3], closes[3]]).all()
    assert np.allclose(opens[4], [0.5, 0.5])
    assert np.allclose(closes[5], opens[5])
    assert np.allclose(closes[-1], [2 / 3, 1 / 3])


@pytest.mark.parametrize(
    "last,rule,due",
    [
        ("2023-12-31", "ME", True),
        ("2023-12-31", "QE", True),
        ("2024-01-31", "QE", False),
        ("2023-12-31", "YE", True),
        ("2024-01-31", "YE", False),
        ("2023-12-31", "none", False),
    ],
)
def test_rebalance_schedule_flags_the_appended_label(last, rule, due):
    index = pd.date_range(end=last, periods=6, freq="ME")
    model = _make_portfolio_model(rebalance_frequency=rule)
    schedule = _rebalance_schedule(index, model)
    assert schedule.index[-1] == index[-1] + pd.offsets.MonthEnd()
    assert bool(schedule.iloc[0]) and bool(schedule.iloc[-1]) is due
    if rule == "none":
        assert schedule.sum() == 1


@pytest.mark.parametrize(
    "cadence,last,appended",
    [
        ("D", "2024-02-29", "2024-03-01"),
        ("B", "2024-03-01", "2024-03-04"),
        ("W-FRI", "2024-02-23", "2024-03-01"),
        ("W-MON", "2024-02-26", "2024-03-04"),
        ("ME", "2024-01-31", "2024-02-29"),
        ("ME", "2023-01-31", "2023-02-28"),
    ],
)
def test_rebalance_schedule_appends_the_next_trading_label(cadence, last, appended):
    index = pd.date_range(end=last, periods=4, freq=cadence)
    model = _make_portfolio_model(trading_frequency=cadence)
    schedule = _rebalance_schedule(index, model)
    assert schedule.index[:-1].equals(index)
    assert schedule.index[-1] == pd.Timestamp(appended)


def test_portfolio_run_publishes_schedule_and_closing_weights():
    days = 400
    values = {
        "A": [100.0 * 1.002**i for i in range(days)],
        "B": [100.0] * days,
        "CASH": [100.0] * days,
    }
    prices = _make_prices(["A", "B", "CASH"], "2003-01-01", days, values)
    model = _make_portfolio_model(rebalance_frequency="QE")
    allocation = _make_portfolio_strategy().run(prices=prices, model=model).allocations
    weights, closing = allocation.weights, allocation.closing_weights
    due = allocation.rebalance_due
    assert closing.index.equals(weights.index)
    assert list(closing.columns) == list(weights.columns)
    assert due.index[:-1].equals(weights.index) and len(due) == len(weights) + 1
    assert not closing.iloc[-1].isna().any()
    assert np.allclose(closing.sum(axis=1), 1.0)
    reset = due.iloc[1:-1].to_numpy()
    assert reset.any() and not reset.all()
    carried_close, carried_open = closing.iloc[:-1][~reset], weights.iloc[1:][~reset]
    assert np.allclose(carried_close, carried_open)
    assert not np.isclose(
        closing.iloc[:-1][reset]["A"], weights.iloc[1:][reset]["A"]
    ).any()
