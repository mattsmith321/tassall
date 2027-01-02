from dataclasses import fields, replace
from datetime import date

import pytest

from tassall.contracts import (
    AllocationSeries,
    BlendAllocation,
    BlendSignals,
    Constituent,
    CurrentModelSignal,
    DecisionReason,
    FundAllocation,
    LbpConfig,
    MetricsResult,
    Model,
    ModelSignals,
    ModelTrade,
    ModelTradesReport,
    PeriodSignal,
    PeriodSignalRow,
    PeriodSignalTable,
    RunSpec,
    RunSummaryRecord,
    SignalContextTable,
    SignalScoreRow,
    SleeveMove,
    SleeveSignal,
    TaaConfig,
    TickerConfig,
    Universe,
    VerifyResult,
)


def test_summary_record_display_family_default():
    assert next(f for f in fields(RunSummaryRecord) if f.name == "family").default == ""


def test_ticker_config_defaults():
    tc = TickerConfig(ticker="SPY", source="YF")
    assert tc.ticker == "SPY"
    assert tc.source == "YF"
    assert tc.valid_from is None
    assert tc.valid_to is None
    assert tc.backfill is None


def test_model_defaults():
    model = Model(
        key="TEST",
        description="Test model",
        strategy="XDM",
    )
    assert model.family == ""
    assert model.num_assets == 1
    assert model.num_defensive_assets == 1
    assert model.max_asset_slots == 1
    assert model.trading_frequency == "ME"
    assert model.source == "YF"
    assert model.taa_config is None
    assert model.portfolio_config is None
    assert model.risk_free_ticker.ticker == "DTB3"
    assert model.risk_free_ticker.source == "FRED"
    assert model.benchmark_ticker.ticker == "VFINX"
    assert model.benchmark_ticker.source == "YF"
    assert model.inflation_ticker == TickerConfig(
        ticker="CPIAUCSL",
        source="FRED",
        backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"),
    )


@pytest.mark.parametrize(
    ("num_assets", "num_defensive_assets", "expected"),
    [(2, 1, 2), (1, 3, 3), (1, 1, 1)],
)
def test_model_max_asset_slots(
    num_assets: int,
    num_defensive_assets: int,
    expected: int,
) -> None:
    model = Model(
        key="TEST",
        description="Test model",
        strategy="XDM",
        num_assets=num_assets,
        num_defensive_assets=num_defensive_assets,
    )

    assert model.max_asset_slots == expected


def test_model_config_with_fixture(basic_model):
    field_names = [field.name for field in fields(Model)]
    assert field_names[0] == "key"
    assert "name" in field_names and "title" not in field_names
    assert basic_model.name == basic_model.key
    assert basic_model.key == "test_model"
    assert basic_model.strategy == "XDM"
    assert len(basic_model.offensive_tickers) == 2
    assert basic_model.offensive_tickers[0].ticker == "SPY"


def test_model_name_fill(basic_model):
    assert replace(basic_model, name="   ").name == basic_model.key
    assert replace(basic_model, name=" Label ").name == " Label "
    assert replace(basic_model, key="Another").name == basic_model.key


@pytest.mark.parametrize("contract", [RunSummaryRecord, SleeveSignal, SleeveMove])
def test_record_name_field(contract):
    names = {field.name for field in fields(contract)}
    assert "name" in names and "title" not in names


def test_run_spec_identity_fields():
    names = [field.name for field in fields(RunSpec)]
    assert names == ["target_model", "overrides", "variant", "key"]


def test_run_record_identity_fields():
    summary_fields = [field.name for field in fields(RunSummaryRecord)]
    assert summary_fields[0] == "key"
    assert "name" in summary_fields and "model_name" not in summary_fields
    assert fields(VerifyResult)[0].name == "key"
    assert [field.name for field in fields(Constituent)] == [
        "reference",
        "weight",
        "published_key",
    ]


def test_summary_record_name_fill():
    from tests.presentation.test_excel import _make_summary_record

    record = _make_summary_record("Summary")
    assert record.name == record.key == "Summary"
    assert replace(record, name="Label").name == "Label"


def test_decision_reason_values():
    assert DecisionReason.BEST_ASSET.value == "best_asset"
    assert DecisionReason.TIMEOUT.value == "timeout"
    assert DecisionReason.TURNOVER.value == "turnover"


def test_taa_config_lbp_raises_without_default_or_override():
    """TaaConfig.lbp() with neither a default nor a per-universe config is
    a configuration hole — must raise, never return None."""
    taa = TaaConfig()  # no default_lbp, no overrides
    with pytest.raises(ValueError, match="no LBP config"):
        taa.lbp(Universe.OFFENSIVE)


def test_taa_config_lbp_override_wins_over_default():
    default = LbpConfig(lengths=[12], units=["M"], weights=[100])
    override = LbpConfig(lengths=[1, 3], units=["M", "M"], weights=[50, 50])
    taa = TaaConfig(default_lbp=default, offensive_lbp=override)
    assert taa.lbp(Universe.OFFENSIVE) is override
    assert taa.lbp(Universe.DEFENSIVE) is default


def test_indicator_config_returns_none_without_taa_config():
    model = Model(key="T", description="", strategy="ASSET")
    assert model.indicator_config(Universe.OFFENSIVE, "LBP") is None


def test_indicator_config_returns_none_for_unknown_indicator():
    taa = TaaConfig(default_lbp=LbpConfig(lengths=[12], units=["M"], weights=[100]))
    model = Model(key="T", description="", strategy="XDM", taa_config=taa)
    assert model.indicator_config(Universe.OFFENSIVE, "MACD") is None


def test_model_trades_contracts_instantiate_with_documented_defaults():
    score_row = SignalScoreRow(ticker="SPY", score=0.12, is_selected=True)
    context = SignalContextTable(
        title="Offensive Selection",
        universe="offensive",
        weighting="PERF",
        rows=[score_row],
    )
    signal = CurrentModelSignal(
        signal_date=date(2026, 8, 14),
        stance="offensive",
        selected_assets=("SPY",),
        selected_weights=(1.0,),
        context_tables=[context],
    )
    trade = ModelTrade(
        number=1,
        start_date=date(2026, 7, 31),
        end_date=date(2026, 8, 31),
        duration=2,
        possession="offensive",
        assets=("SPY",),
        weights=(1.0,),
        model_return=0.05,
        benchmark_return=0.04,
        excess_return=0.01,
    )
    report = ModelTradesReport(trades=[trade], current_signal=signal)

    assert trade.is_open is False
    assert trade.is_partial is False
    assert trade.as_of is None
    assert context.breadth_count is None
    assert context.breadth_threshold is None
    assert trade.assets == ("SPY",)
    assert trade.weights == (1.0,)
    assert signal.selected_assets == ("SPY",)
    assert signal.selected_weights == (1.0,)
    assert signal.awaiting == []
    assert report.current_signal is signal


def test_screen_inputs_and_audit_default_to_none():
    import pandas as pd

    from tassall.contracts import DecisionData, SignalData

    signals = SignalData(by_universe={}, trading_frequency="ME")
    decisions = DecisionData(
        decisions=pd.DataFrame(),
        final_assets=pd.DataFrame(),
        universe_assets={},
        final_possession=pd.Series(dtype=object),
        trading_frequency="ME",
    )
    assert signals.offensive_ranking is None
    assert signals.offensive_period_returns is None
    assert decisions.offensive_screen is None


def test_report_signal_contracts():
    assert ModelTradesReport([], None).signals is None
    for record in (ModelSignals, PeriodSignal, PeriodSignalTable, PeriodSignalRow):
        assert record.__dataclass_params__.frozen


def test_blend_signal_contracts():
    assert fields(MetricsResult)[-1].name == "blend_signals"
    assert fields(MetricsResult)[-1].default is None
    assert SleeveSignal.__dataclass_params__.frozen
    assert BlendSignals.__dataclass_params__.frozen
    for record in (BlendAllocation, FundAllocation, SleeveMove):
        assert record.__dataclass_params__.frozen
    assert fields(BlendSignals)[-1].default is None
    assert {f.name: f.default for f in fields(AllocationSeries)[-2:]} == {
        "closing_weights": None,
        "rebalance_due": None,
    }
