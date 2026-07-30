from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from tassall.allocation.allocation import AllocationLayer
from tassall.contracts import LbpConfig, Model, TaaConfig, TickerConfig
from tassall.decisions.decisions import DecisionLayer
from tassall.indicators.indicators import IndicatorLayer
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.market_data import MarketData
from tassall.market_data.sources.base_source import BaseSource
from tassall.orchestrator import Orchestrator
from tassall.signals.signals import SignalLayer
from tassall.simulation.simulation import SimulationLayer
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
        warmup_periods=12,
        offensive_tickers=[offensive],
        defensive_tickers=[_with_monthly_backfill("DEF")],
        risk_free_ticker=_with_monthly_backfill("RF"),
        benchmark_ticker=offensive,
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
