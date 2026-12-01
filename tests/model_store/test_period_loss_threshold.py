"""Screen validation at the INI and resolved override boundaries."""

from pathlib import Path

import pytest

from tassall.contracts import LbpConfig, TaaConfig
from tassall.model_store.model_store import ModelError, ModelStore
from tassall.orchestrator import _apply_overrides
from tassall.presentation.cli import _expand_sweeps, _parse_set_arg


def section(tmp_path, fields="", defaults=""):
    path = tmp_path / "screen.ini"
    template = Path("configs/tdm.ini").read_text().split("[TDM]")[0]
    path.write_text(template + defaults + "\n[screen]\n" + fields)
    return ModelStore().load_section(path, "screen")


def test_inheritance_and_warmup(tmp_path):
    assert section(tmp_path).period_loss_threshold is None
    defaults = "period_loss_threshold: 10"
    assert (
        section(tmp_path, "period_loss_threshold:", defaults).period_loss_threshold
        is None
    )
    model = section(tmp_path, "lbp_lengths: 1\nlbp_units: D", defaults)
    assert model.period_loss_threshold == 10
    assert model.warmup_days == 93
    store = ModelStore()
    assert _apply_overrides(model, {"trading_frequency": "D"}, store).warmup_days == 10
    assert (
        _apply_overrides(model, {"period_loss_threshold": None}, store).warmup_days == 4
    )
    short = section(tmp_path, "lbp_lengths: 20\nlbp_units: D")
    assert short.warmup_days == 42
    assert (
        _apply_overrides(short, {"period_loss_threshold": 10}, store).warmup_days == 93
    )
    long = section(tmp_path, "", defaults)
    assert long.warmup_days == section(tmp_path).warmup_days
    taa = TaaConfig(default_lbp=LbpConfig([1], ["D"], [100]))
    assert _apply_overrides(long, {"taa_config": taa}, store).warmup_days == 93
    assert (
        _apply_overrides(
            long, {"lbp_lengths": [1], "lbp_units": ["D"]}, store
        ).warmup_days
        == 93
    )
    assert (
        _apply_overrides(section(tmp_path), {"taa_config": taa}, store).warmup_days
        == long.warmup_days
    )


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ("period_loss_threshold: 7.5", "integer"),
        ("period_loss_threshold: 0", "1 to 99"),
        ("period_loss_threshold: -5", "1 to 99"),
        ("period_loss_threshold: 100", "1 to 99"),
        ("trading_frequency: QS", "supports trading_frequency"),
        ("offensive_tickers: YF|SPY PV|SPY", "distinct offensive"),
        ("strategy: ASSET\ntickers: SPY", "only to TAA"),
        ("strategy: PORTFOLIO\ntickers: SPY\nportfolio_weights: 100", "only to TAA"),
    ],
)
def test_invalid_section(tmp_path, fields, reason):
    with pytest.raises(ModelError, match=reason):
        section(tmp_path, fields, "period_loss_threshold: 10")


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"period_loss_threshold": value}, "whole number")
        for value in (7.5, True, "10", 0, 100)
    ]
    + [
        ({"trading_frequency": "QS"}, "supports trading_frequency"),
        ({"offensive_tickers": ["SPY", "SPY"]}, "distinct offensive"),
    ],
)
def test_invalid_final_overrides(tmp_path, overrides, reason):
    model = section(tmp_path, "period_loss_threshold: 10")
    with pytest.raises(ModelError, match=reason):
        _apply_overrides(model, overrides, ModelStore())


def test_portfolio_cannot_bypass_strategy_check():
    store = ModelStore()
    portfolio = store.load("PV-Growth")
    with pytest.raises(ModelError, match="only to TAA"):
        _apply_overrides(
            portfolio,
            {"period_loss_threshold": 10, "taa_config": store.load("TDM").taa_config},
            store,
        )


def test_only_screened_within_role_repeats_fail(tmp_path):
    assert section(tmp_path, "offensive_tickers: SPY SPY").period_loss_threshold is None
    assert (
        section(
            tmp_path, "defensive_tickers: SPY", "period_loss_threshold: 10"
        ).period_loss_threshold
        == 10
    )


def test_cli_scalar_inputs():
    assert _parse_set_arg("period_loss_threshold=10") == ("period_loss_threshold", 10)
    with pytest.raises(ValueError, match="int"):
        _parse_set_arg("period_loss_threshold=7.5")
    variants = _expand_sweeps("TDM", ["period_loss_threshold={5,10,15}"])
    assert [variant.overrides["period_loss_threshold"] for variant in variants] == [
        5,
        10,
        15,
    ]
