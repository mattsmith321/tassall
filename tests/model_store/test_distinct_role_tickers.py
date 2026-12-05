"""Distinct resolved ticker names at the model input boundaries."""

from datetime import date
from pathlib import Path

import pytest

from tassall.model_store.model_store import ModelError, ModelStore
from tassall.orchestrator import _apply_overrides
from tests.fixtures import PORTFOLIO_TEST, TDM_TEST


def load_section(tmp_path, fields, strategy="XDM", extra_sections=""):
    taa = "indicators: LBP\nlbp_lengths: 1\nlbp_units: M\nlbp_weights: 100\n"
    path = tmp_path / "models.ini"
    path.write_text(
        f"[Host]\ndescription: test\nsource: YF\nstrategy: {strategy}\n"
        + (taa if strategy == "XDM" else "")
        + fields
        + "\n"
        + extra_sections,
        encoding="utf-8",
    )
    return ModelStore().load_section(path, "Host", config_dir=tmp_path)


def expected_error(model, details):
    return f"Model '{model}': a ticker may appear only once in a list - {details}"


@pytest.mark.parametrize(
    ("strategy", "fields", "details"),
    [
        (
            "PORTFOLIO",
            "tickers: SPY SPY\nportfolio_weights: 50 50",
            "'tickers' repeats SPY",
        ),
        (
            "PORTFOLIO",
            "tickers: MODEL|spy SPY\nportfolio_weights: 50 50",
            "'tickers' repeats spy",
        ),
        ("XDM", "offensive_tickers: SPY SPY", "'offensive_tickers' repeats SPY"),
        ("XDM", "defensive_tickers: BND BND", "'defensive_tickers' repeats BND"),
        ("XDM", "possession_tickers: SPY SPY", "'possession_tickers' repeats SPY"),
        (
            "XDM",
            "defensive_tickers: BND bnd\noffensive_tickers: spy VEU veu SPY spy",
            "'offensive_tickers' repeats spy, VEU; 'defensive_tickers' repeats BND",
        ),
    ],
)
def test_repeat_at_load(tmp_path, strategy, fields, details):
    with pytest.raises(ModelError) as exc:
        load_section(tmp_path, fields, strategy)
    assert str(exc.value) == expected_error("Host", details)


@pytest.mark.parametrize(
    ("tokens", "first_name"),
    [
        ("YF|SPY CSV|SPY", "SPY"),
        ("SPY:2000-01-01:2010-12-31 SPY:2011-01-01", "SPY"),
        ("SPY>VFINX SPY", "SPY"),
        ("spy SPY", "spy"),
        ("RISKFREE BIL", "BIL"),
    ],
)
def test_repeat_uses_resolved_name(tmp_path, tokens, first_name):
    with pytest.raises(ModelError) as exc:
        load_section(tmp_path, f"offensive_tickers: {tokens}")
    assert str(exc.value) == expected_error(
        "Host", f"'offensive_tickers' repeats {first_name}"
    )


def test_cross_role_reuse(tmp_path):
    model = load_section(
        tmp_path,
        "offensive_tickers: SPY\ndefensive_tickers: SPY BIL\n"
        "possession_tickers: BIL SPY\nbenchmark_ticker: SPY\nrisk_free_ticker: BIL",
    )
    assert model.name == "Host"


@pytest.mark.parametrize(
    ("strategy", "role"), [("XDM", "offensive_tickers"), ("PORTFOLIO", "tickers")]
)
def test_case_variants_in_universe_file(tmp_path, strategy, role):
    (tmp_path / "members.csv").write_text(
        "2020-01-01,aapl\n2020-02-01,AAPL\n", encoding="utf-8"
    )
    with pytest.raises(ModelError) as exc:
        load_section(tmp_path, "universe_file: members.csv", strategy)
    assert str(exc.value) == expected_error("Host", f"'{role}' repeats aapl")


def test_universe_reentry_preserves_one_ticker_with_two_windows(tmp_path):
    (tmp_path / "members.csv").write_text(
        "2020-01-01,AAPL\n2020-02-01,IBM\n2020-03-01,AAPL\n", encoding="utf-8"
    )
    model = load_section(tmp_path, "universe_file: members.csv")
    assert [config.ticker for config in model.offensive_tickers] == ["AAPL", "IBM"]
    assert model.offensive_tickers[0].membership == (
        (date(2020, 1, 2), date(2020, 2, 1)),
        (date(2020, 3, 2), None),
    )


def test_referenced_model_validates_its_own_lists(tmp_path):
    with pytest.raises(ModelError) as exc:
        load_section(
            tmp_path,
            "tickers: MODEL|Inner\nportfolio_weights: 100",
            "PORTFOLIO",
            "[Inner]\ndescription: inner\nstrategy: PORTFOLIO\n"
            "tickers: VTI VTI\nportfolio_weights: 50 50\n",
        )
    assert str(exc.value) == expected_error("Inner", "'tickers' repeats VTI")


def test_every_shipped_section_hydrates():
    store = ModelStore()
    root = Path("configs")
    sections = store.resolve_all(root, with_excluded=True)
    assert sections
    for path, name in sections:
        assert store.load_section(path, name, config_dir=root).name == name


@pytest.mark.parametrize(
    ("model", "role", "other_overrides"),
    [
        (PORTFOLIO_TEST, "tickers", {"portfolio_weights": [50, 50]}),
        (TDM_TEST, "offensive_tickers", {}),
        (TDM_TEST, "defensive_tickers", {}),
        (TDM_TEST, "possession_tickers", {}),
        (TDM_TEST, "offensive_tickers", {"possession_mode": "BREADTH"}),
        (TDM_TEST, "offensive_tickers", {"lbp_lengths": [6]}),
    ],
)
def test_final_overrides_reject_repeat(model, role, other_overrides):
    with pytest.raises(ModelError) as exc:
        _apply_overrides(model, {role: ["spy", "SPY"], **other_overrides}, ModelStore())
    assert str(exc.value) == expected_error(model.name, f"'{role}' repeats spy")


def test_clean_ticker_override():
    model = _apply_overrides(
        TDM_TEST, {"offensive_tickers": ["SPY", "VEU"]}, ModelStore()
    )
    assert [config.ticker for config in model.offensive_tickers] == ["SPY", "VEU"]
