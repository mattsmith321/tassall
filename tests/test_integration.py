from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from tassall.allocation.allocation import AllocationLayer
from tassall.analytics.analytics import _build_current_model_signal
from tassall.contracts import (
    LbpConfig,
    Model,
    PortfolioConfig,
    PriceData,
    TaaConfig,
    TickerConfig,
)
from tassall.decisions.decisions import DecisionLayer
from tassall.indicators.indicators import IndicatorLayer
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.market_data import MarketData
from tassall.market_data.sources.base_source import BaseSource
from tassall.orchestrator import Orchestrator
from tassall.presentation.excel import format_effective_window
from tassall.signals.signals import SignalLayer
from tassall.simulation.simulation import SimulationLayer
from tassall.strategies.buy_and_hold import BuyAndHoldAsset, BuyAndHoldPortfolio
from tassall.strategies.dual_momentum import ExtendedDualMomentum


def _make_frequency_source(
    frames: dict[str, pd.DataFrame],
    frequency: str,
) -> BaseSource:
    source = MagicMock(spec=BaseSource)
    source.source_frequency = frequency
    source.frequency_for.return_value = frequency
    source.fetch.side_effect = lambda ticker: frames[ticker]
    return source


def _make_monthly_prices(
    ticker: str,
    monthly_return: float,
) -> pd.DataFrame:
    index = pd.date_range("1950-12-31", "1955-12-31", freq="ME")
    values = 100.0 * np.power(1.0 + monthly_return, np.arange(len(index)))
    return pd.DataFrame(
        {
            "ticker": ticker,
            "adj_close": values,
        },
        index=pd.DatetimeIndex(index, name="date"),
    )


def _make_daily_prices(
    ticker: str,
    daily_return: float,
) -> pd.DataFrame:
    index = pd.date_range("1955-01-03", "1956-12-31", freq="B")
    values = 100.0 * np.power(1.0 + daily_return, np.arange(len(index)))
    return pd.DataFrame(
        {
            "ticker": ticker,
            "adj_close": values,
        },
        index=pd.DatetimeIndex(index, name="date"),
    )


def _with_monthly_backfill(ticker: str) -> TickerConfig:
    return TickerConfig(
        ticker=ticker,
        source="DAILY",
        backfill=TickerConfig(ticker=f"OLD_{ticker}", source="MONTHLY"),
    )


def _make_model() -> Model:
    offensive = _with_monthly_backfill("OFF")
    return Model(
        name="DEEP-HISTORY-SYNTH",
        description="Synthetic monthly backfill in a daily-native chain",
        strategy="XDM",
        source="DAILY",
        start_date=date(1952, 1, 1),
        end_date=date(1954, 12, 31),
        start_balance=10_000.0,
        trading_frequency="ME",
        num_assets=1,
        warmup_days=403,
        offensive_tickers=[offensive],
        defensive_tickers=[_with_monthly_backfill("DEF")],
        risk_free_ticker=_with_monthly_backfill("RF"),
        benchmark_ticker=offensive,
        inflation_ticker=TickerConfig(ticker="CPI", source="CSV"),
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(
                lengths=[12],
                units=["M"],
                weights=[100],
                weighting="PERF",
            )
        ),
    )


def _make_strategy() -> ExtendedDualMomentum:
    return ExtendedDualMomentum(
        indicator_layer=IndicatorLayer(),
        signal_layer=SignalLayer(),
        decision_layer=DecisionLayer(),
        allocation_layer=AllocationLayer(),
        simulation_layer=SimulationLayer(),
    )


def test_monthly_backfill_remains_complete_through_daily_lbp_pipeline(
    tmp_path: Path,
) -> None:
    daily_frames = {
        "OFF": _make_daily_prices("OFF", 0.0005),
        "DEF": _make_daily_prices("DEF", 0.0002),
        "RF": _make_daily_prices("RF", 0.00005),
    }
    monthly_frames = {
        "OLD_OFF": _make_monthly_prices("OLD_OFF", 0.01),
        "OLD_DEF": _make_monthly_prices("OLD_DEF", 0.005),
        "OLD_RF": _make_monthly_prices("OLD_RF", 0.001),
        "CPI": _make_monthly_prices("CPI", 0.002),
    }
    registry = {
        "DAILY": _make_frequency_source(daily_frames, "D"),
        "MONTHLY": _make_frequency_source(monthly_frames, "ME"),
        "CSV": _make_frequency_source({"CPI": monthly_frames["CPI"]}, "ME"),
    }
    market_data = MarketData(
        fetcher=Fetcher(registry=registry, cache_dir=tmp_path),
        registry=registry,
    )
    model = _make_model()

    prices = market_data.fetch(model)
    Orchestrator.validate_frequency_compatibility(prices, model)
    result = _make_strategy().run(prices=prices, model=model)

    assert set(prices.source_frequencies.values()) == {"D", "ME"}
    assert prices.source_tickers is not None
    assert set(prices.source_tickers["OFF"].dropna()) == {"OLD_OFF"}
    weekend_month_ends = pd.DatetimeIndex(
        ["1952-05-31", "1952-08-31", "1952-11-30"],
        name="date",
    )
    for scores in result.indicator_data.by_universe.values():
        live_scores = scores.loc["1952-01-01":"1954-12-31"]
        assert not live_scores.isna().all(axis=1).any()
        assert live_scores.loc[weekend_month_ends].notna().all().all()

    assert not result.portfolio_value.empty
    assert np.isfinite(result.portfolio_value.to_numpy()).all()


def test_monthly_and_weekly_runs_honor_their_requested_window() -> None:
    index = pd.date_range("1996-01-01", "1999-12-31", freq="B")
    frames = {}
    for offset, ticker in enumerate(["OFF", "DEF", "RF", "CPI"]):
        frames[ticker] = pd.DataFrame(
            {
                "ticker": ticker,
                "adj_close": 100.0 + offset + np.arange(len(index), dtype=float),
            },
            index=pd.DatetimeIndex(index, name="date"),
        )
    fetcher = MagicMock(spec=Fetcher)
    fetcher.fetch.side_effect = lambda config: frames[config.ticker]
    market_data = MarketData(fetcher=fetcher)

    for frequency, first_live in (("ME", "1998-01-31"), ("W-FRI", "1998-01-02")):
        model = Model(
            name=f"WINDOW-{frequency}",
            description="Synthetic requested-window parity",
            strategy="XDM",
            source="DAILY",
            start_date=date(1998, 1, 1),
            end_date=date(1999, 12, 31),
            trading_frequency=frequency,
            num_assets=1,
            warmup_days=403,
            offensive_tickers=[TickerConfig(ticker="OFF", source="DAILY")],
            defensive_tickers=[TickerConfig(ticker="DEF", source="DAILY")],
            risk_free_ticker=TickerConfig(ticker="RF", source="DAILY"),
            benchmark_ticker=TickerConfig(ticker="OFF", source="DAILY"),
            inflation_ticker=TickerConfig(ticker="CPI", source="DAILY"),
            indicators=["LBP"],
            taa_config=TaaConfig(
                default_lbp=LbpConfig(
                    lengths=[12],
                    units=["M"],
                    weights=[100],
                )
            ),
        )

        result = _make_strategy().run(market_data.fetch(model), model)

        assert result.portfolio_value.index[0] == pd.Timestamp(first_live)
        assert result.start_shortfall is False
        assert format_effective_window(model, result)[0] == "1998-01-01"
        assert result.leading_asset_shortfalls == []


def _make_foreign_tail_frames() -> dict[str, pd.DataFrame]:
    stale_index = pd.date_range("2025-12-31", "2026-04-30", freq="ME")
    stale = pd.DataFrame(
        {
            "ticker": ["STALE"] * len(stale_index),
            "adj_close": 100.0 + np.arange(len(stale_index), dtype=float),
        },
        index=pd.DatetimeIndex(stale_index, name="date"),
    )

    live_index = pd.date_range("2025-12-01", "2026-06-30", freq="B")
    live = pd.DataFrame(
        {
            "ticker": ["LIVE"] * len(live_index),
            "adj_close": 100.0 + np.arange(len(live_index), dtype=float),
        },
        index=pd.DatetimeIndex(live_index, name="date"),
    )
    return {"STALE": stale, "LIVE": live}


def _make_foreign_tail_market_data(frames: dict[str, pd.DataFrame]) -> MarketData:
    fetcher = MagicMock(spec=Fetcher)

    def fetch(config: TickerConfig) -> pd.DataFrame:
        if config.ticker == "CPI":
            raise FileNotFoundError("synthetic integration fixture omits CPI")
        return frames[config.ticker]

    fetcher.fetch.side_effect = fetch
    return MarketData(fetcher=fetcher)


def _make_stale_asset_model() -> Model:
    return Model(
        name="STALE-ASSET",
        description="Synthetic stale single-asset model",
        strategy="ASSET",
        tickers=[TickerConfig(ticker="STALE", source="PV")],
        source="PV",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 6, 30),
        trading_frequency="ME",
        risk_free_ticker=TickerConfig(ticker="LIVE", source="YF"),
        benchmark_ticker=TickerConfig(ticker="LIVE", source="YF"),
        inflation_ticker=TickerConfig(ticker="CPI", source="CSV"),
    )


def _make_mixed_portfolio_model() -> Model:
    return Model(
        name="MIXED-TAIL",
        description="Synthetic mixed live/stale portfolio",
        strategy="PORTFOLIO",
        tickers=[
            TickerConfig(ticker="STALE", source="PV"),
            TickerConfig(ticker="LIVE", source="YF"),
        ],
        source="PV",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 6, 30),
        trading_frequency="ME",
        num_assets=2,
        risk_free_ticker=TickerConfig(ticker="LIVE", source="YF"),
        benchmark_ticker=TickerConfig(ticker="LIVE", source="YF"),
        inflation_ticker=TickerConfig(ticker="CPI", source="CSV"),
        portfolio_config=PortfolioConfig(weights=[50, 50], rebalance_frequency="ME"),
    )


def test_stale_single_asset_tail_clips_and_flags_effective_window() -> None:
    model = _make_stale_asset_model()
    prices = _make_foreign_tail_market_data(_make_foreign_tail_frames()).fetch(model)

    trailing = [
        gap
        for gap in prices.coverage_gaps
        if gap.ticker == "STALE" and gap.gap_type == "trailing"
    ]
    assert len(trailing) == 1
    assert trailing[0].data_end == date(2026, 4, 30)

    tail = prices.availability.loc["2026-05-01":, "STALE"]
    assert not tail.empty
    assert not tail.any()

    result = BuyAndHoldAsset(simulation_layer=SimulationLayer()).run(prices, model)

    assert result.effective_end == date(2026, 4, 30)
    assert result.end_shortfall is True
    assert format_effective_window(model, result)[1] == "2026-04-30*"
    assert result.portfolio_value.index[-1] == pd.Timestamp("2026-04-30")
    assert result.period_returns_df is not None
    assert result.period_returns_df.index[-1] == pd.Timestamp("2026-04-30")


def test_stale_ticker_in_live_portfolio_flags_without_clipping() -> None:
    model = _make_mixed_portfolio_model()
    prices = _make_foreign_tail_market_data(_make_foreign_tail_frames()).fetch(model)

    assert any(
        gap.ticker == "STALE" and gap.gap_type == "trailing"
        for gap in prices.coverage_gaps
    )
    tail = prices.availability.loc["2026-05-01":, "STALE"]
    assert not tail.empty
    assert not tail.any()

    result = BuyAndHoldPortfolio(simulation_layer=SimulationLayer()).run(prices, model)

    assert result.effective_end == date(2026, 6, 30)
    assert result.end_shortfall is False
    assert format_effective_window(model, result)[1] == "2026-06-30"
    assert result.portfolio_value.index[-1] == pd.Timestamp("2026-06-30")


def _make_next_close_integration_case(
    *, requested_end: date, open_run: bool
) -> tuple[PriceData, Model]:
    daily_index = pd.date_range("2023-11-01", "2024-03-15", freq="B")
    prices = pd.DataFrame(
        {
            "SPY": np.arange(100.0, 100.0 + len(daily_index)),
            "CASH": np.arange(10.0, 10.0 + len(daily_index)),
            "BM": np.arange(200.0, 200.0 + len(daily_index)),
        },
        index=daily_index,
    )
    price_data = PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=prices.notna(),
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=list(prices.columns),
        source_frequencies={ticker: "D" for ticker in prices},
        execution_prices=prices,
        native_observations={ticker: prices[ticker] for ticker in prices},
    )
    model = Model(
        name="NEXT-CLOSE-INTEGRATION",
        description="Synthetic next-close integration model",
        strategy="ASSET",
        tickers=[TickerConfig(ticker="SPY", source="YF")],
        source="YF",
        start_date=date(2024, 1, 1),
        end_date=requested_end,
        open_run=open_run,
        trading_frequency="ME",
        trade_execution="next_close",
        risk_free_ticker=TickerConfig(ticker="CASH", source="YF"),
        benchmark_ticker=TickerConfig(ticker="BM", source="YF"),
    )
    return price_data, model


def test_open_next_close_strategy_books_effective_edge_without_shortfall() -> None:
    prices, model = _make_next_close_integration_case(
        requested_end=date(2024, 12, 31),
        open_run=True,
    )

    result = BuyAndHoldAsset(simulation_layer=SimulationLayer()).run(prices, model)

    assert result.effective_end == date(2024, 3, 31)
    assert result.end_shortfall is False
    assert format_effective_window(model, result)[1] == "2024-03-31"
    assert result.period_returns.index[-1] == pd.Timestamp("2024-03-31")


def test_historical_next_close_strategy_clips_and_flags_terminal_period() -> None:
    prices, model = _make_next_close_integration_case(
        requested_end=date(2024, 3, 31),
        open_run=False,
    )

    result = BuyAndHoldAsset(simulation_layer=SimulationLayer()).run(prices, model)

    assert result.effective_end == date(2024, 2, 29)
    assert result.end_shortfall is True
    assert format_effective_window(model, result)[1] == "2024-02-29*"
    assert result.period_returns.index[-1] == pd.Timestamp("2024-02-29")


@pytest.mark.parametrize(
    ("n", "gate", "recovered", "first_slot"),
    [
        (1, 110.0, 80.0, "B"),
        (2, 110.0, 80.0, "B"),
        (1, 90.0, 80.0, "B"),
        (1, 110.0, 90.0, "B"),
        (1, 110.0, 90.01, "A"),
    ],
)
def test_period_loss_screen_from_prices_to_holdings(n, gate, recovered, first_slot):
    index = pd.date_range("2023-01-31", periods=6, freq="ME")
    frame = pd.DataFrame(
        {
            "A": [30, 35, 100, 100, recovered, 72],
            "B": [100, 101, 102, 103, 104, 105],
            "GATE": [100, 100, 100, 100, gate, gate],
            "DEF": [100] * 6,
            "RF": [100] * 6,
            "CPI": [100] * 6,
        },
        index=index,
    )
    available = frame.notna()
    available.loc["2023-04-30", "A"] = False
    model = Model(
        name="SCREEN",
        description="",
        strategy="XDM",
        start_date=index[-1].date(),
        end_date=index[-1].date(),
        num_assets=n,
        period_loss_threshold=10,
        indicators=["LBP"],
        taa_config=TaaConfig(default_lbp=LbpConfig([4], ["M"], [100])),
        offensive_tickers=[TickerConfig(ticker=t, source="CSV") for t in ["A", "B"]],
        defensive_tickers=[TickerConfig(ticker="DEF", source="CSV")],
        possession_tickers=[TickerConfig(ticker="GATE", source="CSV")],
        risk_free_ticker=TickerConfig(ticker="RF", source="CSV"),
        benchmark_ticker=TickerConfig(ticker="B", source="CSV"),
        inflation_ticker=TickerConfig(ticker="CPI", source="CSV"),
    )
    prices = PriceData(
        prices=frame,
        returns=frame.pct_change(),
        availability=available,
        date_range=(index[0].date(), index[-1].date()),
        tickers=list(frame),
        source_frequencies=dict.fromkeys(frame, "ME"),
    )
    result = _make_strategy().run(prices=prices, model=model)
    dec = result.decision_data
    signal_date = index[-2]
    period = result.indicator_data.by_universe["offensive"][("A", "period_return")]
    assert pd.isna(period.loc["2023-04-30"])
    assert np.allclose(period.loc[signal_date], recovered / 100 - 1)
    assert (
        dec.universe_assets["offensive"].loc[signal_date, "next_asset_1"] == first_slot
    )
    assert bool(dec.decisions.loc[signal_date, "overridden"]) == (
        first_slot == "B" and n == 1 and gate > 100
    )
    weights = result.allocations.weights.iloc[-1]
    if gate < 100:
        assert weights["DEF"] == 1
    elif n == 2:
        assert weights["A"] == weights["B"] == 0.5
    else:
        assert weights[first_slot] == 1
    assert np.allclose(
        result.period_returns_df["offensive"].iloc[-1],
        frame[first_slot].iloc[-1] / frame[first_slot].iloc[-2] - 1,
    )
    if n == 1 and gate > 100:
        signal = _build_current_model_signal(result, model)
        assert signal.selected_assets == ("B",)
        context = next(t for t in signal.context_tables if t.universe == "offensive")
        assert {row.ticker: row.is_selected for row in context.rows} == {
            "A": False,
            "B": True,
        }


def test_screen_repeats_on_a_terminal_label_with_no_trading_period():
    """A foreign price row past the calendar end creates a new-month label.

    Its scores repeat the last real month, so its screen must too: the leader
    screened out at the real month-end must not come back as the current pick.
    """
    calendar = pd.bdate_range("2024-01-02", "2024-06-28")
    month = calendar.month.to_numpy()
    leader = np.select(
        [month <= 3, month == 4, month == 5], [100.0, 130.0, 160.0], default=140.0
    )
    frame = pd.DataFrame(
        {
            "A": leader,
            "B": 100.0 + np.arange(len(calendar)) * 0.05,
            "GATE": 100.0 + np.arange(len(calendar)) * 0.2,
            "DEF": 100.0,
            "RF": 100.0,
            "CPI": 100.0,
        },
        index=calendar,
    )
    outer = calendar.union(pd.to_datetime(["2024-07-01"]))
    frame = frame.reindex(outer).ffill()
    model = Model(
        name="SCREEN",
        description="",
        strategy="XDM",
        start_date=date(2024, 5, 1),
        end_date=date(2024, 7, 1),
        period_loss_threshold=10,
        indicators=["LBP"],
        taa_config=TaaConfig(default_lbp=LbpConfig([3], ["M"], [100])),
        offensive_tickers=[TickerConfig(ticker=t, source="CSV") for t in ["A", "B"]],
        defensive_tickers=[TickerConfig(ticker="DEF", source="CSV")],
        possession_tickers=[TickerConfig(ticker="GATE", source="CSV")],
        risk_free_ticker=TickerConfig(ticker="RF", source="CSV"),
        benchmark_ticker=TickerConfig(ticker="B", source="CSV"),
        inflation_ticker=TickerConfig(ticker="CPI", source="CSV"),
    )
    prices = PriceData(
        prices=frame,
        returns=frame.pct_change(),
        availability=frame.notna(),
        date_range=(outer[0].date(), outer[-1].date()),
        tickers=list(frame),
        source_frequencies=dict.fromkeys(frame, "D"),
        trading_calendar=calendar,
    )
    indicators = IndicatorLayer().compute(prices, model)
    offensive = indicators.by_universe["offensive"]
    june, july = pd.Timestamp("2024-06-30"), pd.Timestamp("2024-07-31")
    assert list(offensive.index[-2:]) == [june, july]
    # A still leads on its three-month score, but lost 12.5% in June.
    assert (
        offensive.loc[june, ("A", "lbp_score")]
        > offensive.loc[june, ("B", "lbp_score")]
    )
    assert np.allclose(offensive.loc[june, ("A", "period_return")], 140.0 / 160.0 - 1)
    assert np.allclose(
        offensive.loc[july, ("A", "period_return")],
        offensive.loc[june, ("A", "period_return")],
    )
    signals = SignalLayer().compute(indicators, model)
    decisions = DecisionLayer().compute(signals, model)
    assert signals.by_universe["offensive"].loc[
        [june, july], "next_asset_1"
    ].tolist() == [
        "A",
        "A",
    ]
    picks = decisions.universe_assets["offensive"]["next_asset_1"]
    assert picks.loc[[june, july]].tolist() == ["B", "B"]
    assert decisions.offensive_screen.loc[[june, july], "screened_out"].tolist() == [
        "A",
        "A",
    ]
