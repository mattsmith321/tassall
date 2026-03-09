import pytest
from datetime import date
from tassall.contracts import ModelConfig, TickerConfig


@pytest.fixture
def basic_model_config():
    """Minimal valid ModelConfig for use in tests."""
    return ModelConfig(
        name="TEST",
        description="Test model",
        strategy="XDM",
        offensive_tickers=[TickerConfig(ticker="SPY")],
        defensive_tickers=[TickerConfig(ticker="AGG")],
        start_date=date(2020, 1, 1),
        end_date=date(2023, 12, 31),
        risk_free_ticker="BIL",
        benchmark_ticker="SPY",
    )