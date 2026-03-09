from datetime import date
from tassall.contracts import (
    ModelConfig,
    TickerConfig,
    DecisionReason,
)


def test_ticker_config_defaults():
    tc = TickerConfig(ticker="SPY")
    assert tc.ticker == "SPY"
    assert tc.valid_from is None
    assert tc.valid_to is None
    assert tc.backfill is None


def test_model_config_defaults():
    config = ModelConfig(
        name="TEST",
        description="Test model",
        strategy="XDM",
    )
    assert config.num_assets == 1
    assert config.trading_frequency == "ME"
    assert config.data_source == "yfinance"
    assert config.lbp_weighting == "PERF"


def test_model_config_with_fixture(basic_model_config):
    assert basic_model_config.name == "TEST"
    assert basic_model_config.strategy == "XDM"
    assert len(basic_model_config.offensive_tickers) == 1
    assert basic_model_config.offensive_tickers[0].ticker == "SPY"


def test_decision_reason_values():
    assert DecisionReason.BEST_ASSET.value == "best_asset"
    assert DecisionReason.TIMEOUT.value == "timeout"
    assert DecisionReason.TURNOVER.value == "turnover"