from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from tassall.allocation.allocation import AllocationLayer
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
        inflation_ticker=TickerConfig(ticker="CPI", source="CUSTOM"),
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
        "CUSTOM": _make_frequency_source({"CPI": monthly_frames["CPI"]}, "ME"),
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
        inflation_ticker=TickerConfig(ticker="CPI", source="CUSTOM"),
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
        inflation_ticker=TickerConfig(ticker="CPI", source="CUSTOM"),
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
