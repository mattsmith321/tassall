from datetime import date
from tassall.contracts import (
    Model,
    TickerConfig,
    DecisionReason,
)


def test_ticker_config_defaults():
    tc = TickerConfig(ticker="SPY", source="YF")
    assert tc.ticker == "SPY"
    assert tc.source == "YF"
    assert tc.valid_from is None
    assert tc.valid_to is None
    assert tc.backfill is None


def test_model_defaults():
    model = Model(
        name="TEST",
        description="Test model",
        strategy="XDM",
    )
    assert model.num_assets == 1
    assert model.trading_frequency == "ME"
    assert model.data_source == "YF"
    assert model.lbp_weighting == "PERF"
    assert model.risk_free_ticker.ticker == "CASH"
    assert model.risk_free_ticker.source == "PV"
    assert model.benchmark_ticker.ticker == "VFINX"
    assert model.benchmark_ticker.source == "YF"


def test_model_config_with_fixture(basic_model):
    assert basic_model.name == "test_model"
    assert basic_model.strategy == "XDM"
    assert len(basic_model.offensive_tickers) == 2
    assert basic_model.offensive_tickers[0].ticker == "SPY"


def test_decision_reason_values():
    assert DecisionReason.BEST_ASSET.value == "best_asset"
    assert DecisionReason.TIMEOUT.value == "timeout"
    assert DecisionReason.TURNOVER.value == "turnover"