from datetime import date
from tassall.contracts import (
    Model,
    TickerConfig,
    DecisionReason,
)


def test_ticker_config_defaults():
    tc = TickerConfig(ticker="SPY")
    assert tc.ticker == "SPY"
    assert tc.valid_from is None
    assert tc.valid_to is None
    assert tc.backfill is None


def test_model_defaults():
    # Only the three required positional fields need to be supplied.
    # All others have defaults defined in contracts.py.
    model = Model(
        name="TEST",
        description="Test model",
        strategy="XDM",
    )
    assert model.num_assets == 1
    assert model.trading_frequency == "ME"
    assert model.data_source == "yfinance"
    assert model.lbp_weighting == "PERF"


def test_model_config_with_fixture(basic_model):
    assert basic_model.name == "test_model"
    assert basic_model.strategy == "XDM"
    assert len(basic_model.offensive_tickers) == 2
    assert basic_model.offensive_tickers[0].ticker == "SPY"


def test_decision_reason_values():
    assert DecisionReason.BEST_ASSET.value == "best_asset"
    assert DecisionReason.TIMEOUT.value == "timeout"
    assert DecisionReason.TURNOVER.value == "turnover"