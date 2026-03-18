"""
test_simulation.py — Simulation layer test suite.

Mirrors the structure of tests/allocation/test_allocation.py.

## Test classes

  TestWarmupTruncation  — warmup rows dropped correctly; start_date boundary
  TestPeriodReturns     — asset return computation, dot product, column alignment
  TestPortfolioValue    — compounding correctness, start_balance application
  TestWeightAlignment   — reindex ffill behaviour, ffill DEBUG logging
  TestMultiAsset        — multi-ticker dot product with equal weights
  TestEdgeCases         — NaN in live returns, single-period backtest, flat prices

## Conventions (from DECISIONS.md)

  - Build minimal synthetic AllocationSeries and PriceData in helpers —
    do not call upstream layers from simulation tests (unit test boundary).
  - np.allclose() for float comparisons on Series/arrays, never pytest.approx.
  - Label-based NaN injection, not position-based.
  - One class per logical group.
"""

from __future__ import annotations

import logging
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    AllocationSeries,
    BacktestResult,
    DecisionData,
    Model,
    PriceData,
    SignalData,
    TickerConfig,
)
from tassall.simulation.simulation import (
    SimulationLayer,
    _compute_asset_returns,
    _compute_period_prices,
    _compute_period_returns,
    _compute_portfolio_value,
    _truncate_weights,
)


# ===========================================================================
# Shared test fixtures and helpers
# ===========================================================================


def _make_monthly_index(n: int, start: str = "1998-01-31") -> pd.DatetimeIndex:
    """Return a month-end DatetimeIndex of length n starting at start."""
    return pd.date_range(start=start, periods=n, freq="ME")


def _make_model(
    start_date: date = date(1998, 1, 1),
    end_date: date = date(1998, 12, 31),
    start_balance: float = 10_000.0,
    trading_frequency: str = "ME",
    offensive: list[str] | None = None,
    defensive: list[str] | None = None,
    num_assets: int = 1,
) -> Model:
    """Build a minimal Model for simulation tests."""
    off = offensive or ["SPY"]
    dfn = defensive or ["AGG"]
    return Model(
        name="test",
        description="test model",
        strategy="XDM",
        start_date=start_date,
        end_date=end_date,
        start_balance=start_balance,
        trading_frequency=trading_frequency,
        offensive_tickers=[TickerConfig(ticker=t, source="YF") for t in off],
        defensive_tickers=[TickerConfig(ticker=t, source="YF") for t in dfn],
        risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
        num_assets=num_assets,
    )


def _make_prices(
    tickers: list[str],
    daily_index: pd.DatetimeIndex,
    values: dict[str, list[float]] | None = None,
) -> PriceData:
    """
    Build a minimal PriceData with synthetic daily prices.

    If values is None, all tickers get a flat price of 100.0.
    values maps ticker → list of floats matching len(daily_index).
    """
    if values is None:
        price_data = {t: [100.0] * len(daily_index) for t in tickers}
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


def _make_weights(
    index: pd.DatetimeIndex,
    tickers: list[str],
    rows: list[list[float | None]],
) -> pd.DataFrame:
    """
    Build a weights DataFrame from explicit row values.

    Use None in rows to indicate a warmup (NaN) row.
    """
    data = []
    for row in rows:
        if row is None:
            data.append([float("nan")] * len(tickers))
        else:
            data.append(row)
    return pd.DataFrame(data, index=index, columns=tickers, dtype=float)


def _make_allocation(
    index: pd.DatetimeIndex,
    tickers: list[str],
    rows: list[list[float | None]],
) -> AllocationSeries:
    """Build a minimal AllocationSeries for simulation tests."""
    weights = _make_weights(index, tickers, rows)
    possession = pd.Series(
        ["offensive"] * len(index), index=index, dtype=object, name="possession"
    )
    chosen_assets = pd.DataFrame(
        {"final_asset_1": ["SPY"] * len(index)}, index=index, dtype=object
    )
    signal_period = index.to_series().shift(1).rename("signal_period")
    return AllocationSeries(
        weights=weights,
        possession=possession,
        chosen_assets=chosen_assets,
        signal_period=signal_period,
    )


def _make_passthrough_signals(index: pd.DatetimeIndex) -> SignalData:
    """Build a minimal SignalData stub for pass-through tests."""
    return SignalData(
        by_universe={
            "possession": pd.DataFrame(
                {"next_possession": ["offensive"] * len(index)}, index=index
            ),
            "offensive": pd.DataFrame(
                {"next_asset_1": ["SPY"] * len(index)}, index=index
            ),
            "defensive": pd.DataFrame(
                {"next_asset_1": ["AGG"] * len(index)}, index=index
            ),
        },
        trading_frequency="ME",
    )


def _make_passthrough_decisions(index: pd.DatetimeIndex) -> DecisionData:
    """Build a minimal DecisionData stub for pass-through tests."""
    return DecisionData(
        decisions=pd.DataFrame(
            {
                "signal_reason": ["best_asset"] * len(index),
                "final_reason": ["best_asset"] * len(index),
                "overridden": [False] * len(index),
                "override_cause": [None] * len(index),
            },
            index=index,
            dtype=object,
        ),
        final_assets=pd.DataFrame(
            {"final_asset_1": ["SPY"] * len(index)}, index=index, dtype=object
        ),
        final_possession=pd.Series(
            ["offensive"] * len(index), index=index, dtype=object
        ),
        trading_frequency="ME",
    )


# ===========================================================================
# TestWarmupTruncation
# ===========================================================================


class TestWarmupTruncation:
    """Warmup rows are dropped correctly; start_date boundary is inclusive."""

    def test_rows_before_start_date_are_dropped(self):
        """All rows with index.date < start_date must be removed."""
        index = _make_monthly_index(6, start="1997-08-31")
        # index: 1997-08-31, 1997-09-30, ..., 1998-01-31
        tickers = ["SPY"]
        rows = [None, None, [1.0], [1.0], [1.0], [1.0]]
        weights = _make_weights(index, tickers, rows)

        start_date = date(1998, 1, 1)
        result = _truncate_weights(weights, start_date)

        # Only 1998-01-31 should survive
        assert len(result) == 1
        assert result.index[0].date() == date(1998, 1, 31)

    def test_start_date_row_is_included(self):
        """Row on start_date (or first period >= start_date) must be present."""
        index = pd.DatetimeIndex(["1997-12-31", "1998-01-31", "1998-02-28"])
        tickers = ["SPY"]
        weights = pd.DataFrame(
            {"SPY": [float("nan"), 1.0, 1.0]}, index=index, dtype=float
        )
        result = _truncate_weights(weights, date(1998, 1, 1))
        assert pd.Timestamp("1998-01-31") in result.index

    def test_row_count_matches_live_periods(self):
        """Row count after truncation equals periods on or after start_date."""
        index = _make_monthly_index(12, start="1997-01-31")
        tickers = ["SPY"]
        rows = [None] * 3 + [[1.0]] * 9
        weights = _make_weights(index, tickers, rows)

        # start_date = 1997-04-01 → keeps 1997-04-30 through 1997-12-31 = 9 rows
        result = _truncate_weights(weights, date(1997, 4, 1))
        assert len(result) == 9

    def test_no_warmup_rows_in_result(self):
        """After truncation, no NaN rows should remain (assuming start_date covers live data)."""
        index = _make_monthly_index(6, start="1997-08-31")
        tickers = ["SPY"]
        rows = [None, None, [1.0], [1.0], [1.0], [1.0]]
        weights = _make_weights(index, tickers, rows)

        result = _truncate_weights(weights, date(1997, 10, 1))
        # 4 live rows: 1997-10-31 through 1998-01-31
        assert not result.isna().all(axis=1).any()

    def test_all_rows_live_when_start_date_before_index(self):
        """If start_date precedes the entire index, all rows are retained."""
        index = _make_monthly_index(4, start="1998-01-31")
        tickers = ["SPY"]
        rows = [[1.0]] * 4
        weights = _make_weights(index, tickers, rows)

        result = _truncate_weights(weights, date(1990, 1, 1))
        assert len(result) == 4

    def test_portfolio_value_first_date_is_on_or_after_start_date(self):
        """BacktestResult.portfolio_value must start on or after model.start_date."""
        # 3 warmup + 6 live months
        index = _make_monthly_index(9, start="1997-10-31")
        tickers = ["SPY"]

        # Build daily prices covering the full window
        daily = pd.date_range("1997-10-01", "1998-06-30", freq="B")
        # SPY rises steadily: 100 → ~109 over the window
        spy_prices = [100.0 + i * 0.05 for i in range(len(daily))]
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        # Live rows: SPY = 1.0 weight
        rows = [None, None, None] + [[1.0]] * 6
        allocation = _make_allocation(index, tickers, rows)

        model = _make_model(
            start_date=date(1998, 1, 1),
            end_date=date(1998, 6, 30),
            start_balance=10_000.0,
        )
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(allocation, prices, signals, decisions, model)

        assert result.portfolio_value.index[0].date() >= model.start_date


# ===========================================================================
# TestPeriodReturns
# ===========================================================================


class TestPeriodReturns:
    """Asset return computation and weighted dot product."""

    def test_single_asset_known_return(self):
        """Single ticker, known price path → known period return."""
        # Prices: Jan=100, Feb=105, Mar=102
        # Returns: Jan=NaN (no prior), Feb=+5%, Mar=-2.857%
        index = pd.DatetimeIndex(["1998-01-31", "1998-02-28", "1998-03-31"])
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 105.0, 102.0]}, index=index, dtype=float
        )
        weights = pd.DataFrame(
            {"SPY": [1.0, 1.0, 1.0]}, index=index, dtype=float
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        # Feb return: 105/100 - 1 = 0.05
        assert np.isclose(period_returns.loc["1998-02-28"], 0.05, rtol=1e-6)
        # Mar return: 102/105 - 1 ≈ -0.028571
        assert np.isclose(period_returns.loc["1998-03-31"], -2.0 / 70.0, rtol=1e-6)

    def test_zero_weight_ticker_contributes_nothing(self):
        """Ticker with weight=0.0 must not affect the period return."""
        index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 110.0], "AGG": [50.0, 200.0]},
            index=index,
            dtype=float,
        )
        # SPY: full weight. AGG: huge return but zero weight.
        weights = pd.DataFrame(
            {"SPY": [1.0, 1.0], "AGG": [0.0, 0.0]},
            index=index,
            dtype=float,
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        # Only SPY's return should appear: 110/100 - 1 = 0.10
        assert np.isclose(period_returns.loc["1998-02-28"], 0.10, rtol=1e-6)

    def test_period_returns_has_no_nan_after_fill(self):
        """period_returns must contain no NaN values after _compute_period_returns."""
        index = _make_monthly_index(4)
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 102.0, 104.0, 103.0]}, index=index, dtype=float
        )
        weights = pd.DataFrame({"SPY": [1.0] * 4}, index=index, dtype=float)

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        assert not period_returns.isna().any()

    def test_period_returns_series_name(self):
        """period_returns Series must be named 'period_return'."""
        index = _make_monthly_index(3)
        period_prices = pd.DataFrame({"SPY": [100.0, 102.0, 104.0]}, index=index)
        weights = pd.DataFrame({"SPY": [1.0, 1.0, 1.0]}, index=index, dtype=float)

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        assert period_returns.name == "period_return"

    def test_compute_period_prices_takes_last_price_of_period(self):
        """_compute_period_prices must use the last daily price of each month."""
        # Build a daily index for Jan-Feb 1998
        daily = pd.date_range("1998-01-01", "1998-02-28", freq="B")
        prices_list = list(range(1, len(daily) + 1))  # 1, 2, 3, ...
        prices_df = pd.DataFrame({"SPY": prices_list}, index=daily, dtype=float)

        result = _compute_period_prices(prices_df, "ME")

        # Jan last business day — must be 1998-01-30 (price = 22, the last B-day in Jan)
        jan_last_bday = pd.date_range("1998-01-01", "1998-01-31", freq="B")[-1]
        jan_price = prices_df.loc[jan_last_bday, "SPY"]
        assert result.loc["1998-01-31", "SPY"] == jan_price


# ===========================================================================
# TestPortfolioValue
# ===========================================================================


class TestPortfolioValue:
    """Compounding correctness and start_balance application."""

    def test_single_period_compounds_correctly(self):
        """portfolio_value[0] = start_balance * (1 + period_return[0])."""
        index = _make_monthly_index(1)
        returns = pd.Series([0.05], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert np.isclose(pv.iloc[0], 10_500.0, rtol=1e-9)

    def test_compounding_over_multiple_periods(self):
        """portfolio_value compounds correctly: start * product(1 + r_i)."""
        index = _make_monthly_index(3)
        # +10%, -5%, +8%
        returns = pd.Series([0.10, -0.05, 0.08], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        expected_0 = 10_000.0 * 1.10
        expected_1 = expected_0 * 0.95
        expected_2 = expected_1 * 1.08

        assert np.isclose(pv.iloc[0], expected_0, rtol=1e-9)
        assert np.isclose(pv.iloc[1], expected_1, rtol=1e-9)
        assert np.isclose(pv.iloc[2], expected_2, rtol=1e-9)

    def test_zero_return_period_holds_value(self):
        """A 0.0 period return must leave portfolio_value unchanged."""
        index = _make_monthly_index(3)
        returns = pd.Series([0.05, 0.0, 0.03], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert np.isclose(pv.iloc[1], pv.iloc[0], rtol=1e-9)

    def test_portfolio_value_series_name(self):
        """portfolio_value Series must be named 'portfolio_value'."""
        index = _make_monthly_index(2)
        returns = pd.Series([0.01, 0.02], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert pv.name == "portfolio_value"

    def test_portfolio_value_index_matches_period_returns(self):
        """portfolio_value index must be identical to period_returns index."""
        index = _make_monthly_index(5)
        returns = pd.Series([0.01] * 5, index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert pv.index.equals(returns.index)

    def test_negative_return_reduces_value(self):
        """A negative return must reduce portfolio_value below start_balance."""
        index = _make_monthly_index(1)
        returns = pd.Series([-0.10], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert pv.iloc[0] < 10_000.0
        assert np.isclose(pv.iloc[0], 9_000.0, rtol=1e-9)


# ===========================================================================
# TestWeightAlignment
# ===========================================================================


class TestWeightAlignment:
    """reindex ffill behaviour; DEBUG logging when ffill fires."""

    def test_aligned_index_no_ffill_needed(self):
        """When weights_index matches period_prices index exactly, no ffill is needed."""
        index = _make_monthly_index(4)
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 102.0, 104.0, 103.0]}, index=index, dtype=float
        )
        result = _compute_asset_returns(period_prices, index)

        # Result index must match weights_index exactly
        assert result.index.equals(index)

    def test_ffill_resolves_calendar_mismatch(self):
        """Weights index dates not in period_prices are filled from the prior period."""
        # period_prices has "business-day" month-ends; weights has calendar month-ends
        prices_index = pd.DatetimeIndex(["1998-01-30", "1998-02-27"])  # Fri
        weights_index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])  # Sat (calendar)
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 105.0]}, index=prices_index, dtype=float
        )

        result = _compute_asset_returns(period_prices, weights_index)

        # Result must be indexed to weights_index
        assert result.index.equals(weights_index)
        # 1998-02-28 not in prices_index → filled from 1998-02-27 → return = 105/100-1 = 0.05
        assert np.isclose(result.loc["1998-02-28", "SPY"], 0.05, rtol=1e-6)

    def test_ffill_logs_debug_message(self, caplog):
        """A DEBUG message must be emitted when any weights_index date requires ffill."""
        prices_index = pd.DatetimeIndex(["1998-01-30", "1998-02-27"])
        weights_index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 105.0]}, index=prices_index, dtype=float
        )

        with caplog.at_level(logging.DEBUG, logger="tassall.simulation"):
            _compute_asset_returns(period_prices, weights_index)

        assert any(
            "ffill" in record.message.lower() for record in caplog.records
        ), "Expected a DEBUG log mentioning ffill for misaligned dates"


# ===========================================================================
# TestMultiAsset
# ===========================================================================


class TestMultiAsset:
    """Multi-ticker dot product with equal weights."""

    def test_two_asset_equal_weight_return_is_average(self):
        """50/50 split across two assets → period return = average of the two returns."""
        index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 110.0], "AGG": [100.0, 104.0]},
            index=index,
            dtype=float,
        )
        weights = pd.DataFrame(
            {"SPY": [0.5, 0.5], "AGG": [0.5, 0.5]},
            index=index,
            dtype=float,
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        # SPY return Feb: +10%, AGG return Feb: +4% → portfolio: +7%
        expected = (0.10 + 0.04) / 2
        assert np.isclose(period_returns.loc["1998-02-28"], expected, rtol=1e-9)

    def test_three_asset_equal_weight(self):
        """1/3 weight each across three assets → return = arithmetic mean."""
        index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])
        period_prices = pd.DataFrame(
            {
                "SPY": [100.0, 106.0],
                "AGG": [100.0, 102.0],
                "GLD": [100.0, 109.0],
            },
            index=index,
            dtype=float,
        )
        w = 1.0 / 3.0
        weights = pd.DataFrame(
            {"SPY": [w, w], "AGG": [w, w], "GLD": [w, w]},
            index=index,
            dtype=float,
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        expected = (0.06 + 0.02 + 0.09) / 3
        assert np.isclose(period_returns.loc["1998-02-28"], expected, rtol=1e-9)

    def test_alternating_offensive_defensive_dot_product(self):
        """Weights switching between tickers month-to-month compute correctly."""
        index = pd.DatetimeIndex(
            ["1998-01-31", "1998-02-28", "1998-03-31", "1998-04-30"]
        )
        period_prices = pd.DataFrame(
            {
                "SPY": [100.0, 105.0, 103.0, 108.0],
                "AGG": [100.0, 101.0, 102.0, 100.5],
            },
            index=index,
            dtype=float,
        )
        # Month 1: SPY=1.0, AGG=0.0
        # Month 2: SPY=0.0, AGG=1.0
        # Month 3: SPY=1.0, AGG=0.0
        # Month 4: SPY=0.0, AGG=1.0
        weights = pd.DataFrame(
            {
                "SPY": [1.0, 0.0, 1.0, 0.0],
                "AGG": [0.0, 1.0, 0.0, 1.0],
            },
            index=index,
            dtype=float,
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        # Feb: SPY weight=0 → use AGG return = 101/100-1 = 0.01
        assert np.isclose(period_returns.loc["1998-02-28"], 0.01, rtol=1e-6)
        # Mar: SPY weight=1 → SPY return = 103/105-1 ≈ -0.019048
        assert np.isclose(
            period_returns.loc["1998-03-31"], 103.0 / 105.0 - 1.0, rtol=1e-6
        )


# ===========================================================================
# TestEdgeCases
# ===========================================================================


class TestEdgeCases:
    """NaN in live returns, single-period backtest, flat prices, contract fields."""

    def test_nan_live_return_treated_as_zero(self):
        """NaN asset return in live period must be treated as 0.0 (hold at prior value)."""
        index = _make_monthly_index(3)
        # SPY has a NaN return in the second period
        asset_returns = pd.DataFrame(
            {"SPY": [0.05, float("nan"), 0.03]}, index=index, dtype=float
        )
        weights = pd.DataFrame({"SPY": [1.0, 1.0, 1.0]}, index=index, dtype=float)

        period_returns = _compute_period_returns(weights, asset_returns)

        # Second period: NaN → 0.0
        assert np.isclose(period_returns.iloc[1], 0.0, rtol=1e-9)
        # Other periods unaffected
        assert np.isclose(period_returns.iloc[0], 0.05, rtol=1e-9)
        assert np.isclose(period_returns.iloc[2], 0.03, rtol=1e-9)

    def test_nan_live_return_logs_warning(self, caplog):
        """A WARNING must be logged when a NaN return is found in the live period."""
        index = _make_monthly_index(2)
        asset_returns = pd.DataFrame(
            {"SPY": [float("nan"), 0.03]}, index=index, dtype=float
        )
        weights = pd.DataFrame({"SPY": [1.0, 1.0]}, index=index, dtype=float)

        with caplog.at_level(logging.WARNING, logger="tassall.simulation"):
            _compute_period_returns(weights, asset_returns)

        assert any(
            record.levelno == logging.WARNING for record in caplog.records
        ), "Expected a WARNING log for NaN period return"

    def test_single_period_backtest(self):
        """A one-period backtest produces a single-row BacktestResult."""
        index = _make_monthly_index(1, start="1998-01-31")
        tickers = ["SPY"]

        daily = pd.date_range("1997-12-01", "1998-01-31", freq="B")
        # Dec end ~100, Jan end ~105
        n = len(daily)
        mid = n // 2
        spy_prices = [100.0] * mid + [105.0] * (n - mid)
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        allocation = _make_allocation(index, tickers, [[1.0]])
        model = _make_model(
            start_date=date(1998, 1, 1),
            end_date=date(1998, 1, 31),
            start_balance=10_000.0,
        )
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(allocation, prices, signals, decisions, model)

        assert len(result.portfolio_value) == 1
        assert len(result.period_returns) == 1

    def test_flat_prices_produce_zero_returns_and_flat_portfolio(self):
        """Flat prices (no change) → 0% returns and portfolio stays at start_balance."""
        index = _make_monthly_index(4)
        tickers = ["SPY"]

        # All prices flat at 100.0
        daily = pd.date_range("1997-09-01", "1998-01-31", freq="B")
        prices = _make_prices(["SPY"], daily, {"SPY": [100.0] * len(daily)})

        rows = [[1.0]] * 4
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(start_date=date(1998, 1, 1), start_balance=10_000.0)
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(allocation, prices, signals, decisions, model)

        # All period returns should be 0.0
        assert np.allclose(result.period_returns.values, 0.0, atol=1e-10)
        # All portfolio values should equal start_balance
        assert np.allclose(result.portfolio_value.values, 10_000.0, atol=1e-6)

    def test_backtest_result_contract_fields(self):
        """BacktestResult must carry all six contracted fields with correct types."""
        index = _make_monthly_index(3)
        tickers = ["SPY"]

        daily = pd.date_range("1997-10-01", "1998-03-31", freq="B")
        spy_prices = [100.0 + i * 0.1 for i in range(len(daily))]
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        rows = [[1.0]] * 3
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(start_date=date(1998, 1, 1))
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(allocation, prices, signals, decisions, model)

        assert isinstance(result, BacktestResult)
        assert isinstance(result.portfolio_value, pd.Series)
        assert isinstance(result.period_returns, pd.Series)
        assert isinstance(result.allocations, AllocationSeries)
        assert isinstance(result.price_data, PriceData)
        assert isinstance(result.signal_data, SignalData)
        assert isinstance(result.decision_data, DecisionData)

    def test_passthrough_fields_are_identical_objects(self):
        """allocations, price_data, signal_data, decision_data must be the same
        objects passed in — not copies."""
        index = _make_monthly_index(3)
        tickers = ["SPY"]

        daily = pd.date_range("1997-10-01", "1998-03-31", freq="B")
        spy_prices = [100.0 + i * 0.1 for i in range(len(daily))]
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        rows = [[1.0]] * 3
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(start_date=date(1998, 1, 1))
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(allocation, prices, signals, decisions, model)

        assert result.allocations is allocation
        assert result.price_data is prices
        assert result.signal_data is signals
        assert result.decision_data is decisions

    def test_portfolio_value_no_nan(self):
        """portfolio_value must contain no NaN values in the live period."""
        index = _make_monthly_index(6)
        tickers = ["SPY"]

        daily = pd.date_range("1997-07-01", "1998-06-30", freq="B")
        spy_prices = [100.0 + i * 0.05 for i in range(len(daily))]
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        rows = [[1.0]] * 6
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(start_date=date(1998, 1, 1), end_date=date(1998, 6, 30))
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(allocation, prices, signals, decisions, model)

        assert not result.portfolio_value.isna().any()
        assert not result.period_returns.isna().any()