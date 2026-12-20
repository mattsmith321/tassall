"""Cross-layer regression tests for point-in-time universe membership."""

import logging
from datetime import date

import numpy as np
import pandas as pd
import pytest

import tassall.indicators.indicators as indicators_module
from tassall.allocation.allocation import AllocationLayer
from tassall.contracts import (
    CoverageGap,
    DecisionData,
    DecisionReason,
    IndicatorData,
    LbpConfig,
    Model,
    PortfolioConfig,
    PriceData,
    SignalData,
    TaaConfig,
    TickerConfig,
)
from tassall.decisions.decisions import DecisionLayer
from tassall.indicators.indicators import IndicatorLayer
from tassall.market_data.market_data import (
    DataCoverageError,
    _append_partial_last_row_gaps,
    _check_coverage,
    _membership_mask,
    _partial_candidates,
    _pricedata_key,
)
from tassall.model_store.model_store import (
    ModelError,
    ModelStore,
    validate_universe_role_disjointness,
)
from tassall.orchestrator import _apply_overrides
from tassall.signals.signals import SignalLayer
from tassall.simulation.simulation import (
    AssetLeadingShortfall,
    _leading_asset_shortfalls,
)
from tassall.strategies.buy_and_hold import (
    _build_portfolio_allocation,
    _membership_eligibility,
    _membership_weight_rows,
)


def _member(ticker: str, *windows: tuple[date, date | None]) -> TickerConfig:
    return TickerConfig(ticker, "YF", membership=windows)


_TEST_DEFAULTS = """[DEFAULT]
source: YF
trading_frequency: ME
trade_execution: signal_close
num_assets: 1
risk_free_ticker: RF
benchmark_ticker: BM
inflation_ticker: FRED|INF
start_date: 2020-01-01
end_date: 2022-12-31
start_balance: 10000
"""


def _write_universe_model(tmp_path, body: str, universe: str = "2020-12-31,MEMBER\n"):
    (tmp_path / "defaults.ini").write_text(_TEST_DEFAULTS, encoding="utf-8")
    (tmp_path / "universe.csv").write_text(universe, encoding="utf-8")
    (tmp_path / "model.ini").write_text(
        f"[MODEL]\ndescription: test\n{body}", encoding="utf-8"
    )
    return ModelStore(config_dir=tmp_path)


@pytest.mark.parametrize(
    "body",
    [
        "strategy: XDM\nuniverse_file: universe.csv\noffensive_tickers: OTHER\n"
        "defensive_tickers: DEF\nindicators: LBP\nlbp_lengths: 1\nlbp_units: M\n"
        "lbp_weights: 100\n",
        "strategy: PORTFOLIO\nuniverse_file: universe.csv\ntickers: OTHER\n",
        "strategy: PORTFOLIO\nuniverse_file: universe.csv\nportfolio_weights: 100\n",
        "strategy: ASSET\nuniverse_file: universe.csv\ntickers: OTHER\n",
    ],
)
def test_universe_file_exclusivity_errors(tmp_path, body):
    store = _write_universe_model(tmp_path, body)

    with pytest.raises(ModelError, match="universe_file"):
        store.load("MODEL")


@pytest.mark.parametrize("strategy", ["XDM", "PORTFOLIO"])
@pytest.mark.parametrize(
    "role",
    [
        "defensive_tickers",
        "possession_tickers",
        "risk_free_ticker",
        "benchmark_ticker",
        "inflation_ticker",
    ],
)
def test_universe_members_are_disjoint_from_every_non_owned_role(strategy, role):
    member = _member("DUP", (date(2020, 1, 1), None))
    model = Model("M", "test", strategy)
    if strategy == "XDM":
        model.offensive_tickers = [member]
    else:
        model.tickers = [member]
        model.portfolio_config = PortfolioConfig(weights=[])
    if role.endswith("_tickers"):
        setattr(model, role, [TickerConfig("DUP", "YF")])
    else:
        setattr(model, role, TickerConfig("DUP", "YF"))

    with pytest.raises(ModelError, match=role):
        validate_universe_role_disjointness(model)


def test_universe_file_relative_path_resolves_from_config_root(tmp_path):
    nested = tmp_path / "data"
    nested.mkdir()
    store = _write_universe_model(
        tmp_path,
        "strategy: XDM\nuniverse_file: data/universe.csv\ndefensive_tickers: DEF\n"
        "indicators: LBP\nlbp_lengths: 1\nlbp_units: M\nlbp_weights: 100\n",
    )
    (tmp_path / "universe.csv").replace(nested / "universe.csv")

    model = store.load("MODEL")

    assert model.offensive_tickers == [_member("MEMBER", (date(2021, 1, 1), None))]


def test_universe_file_resolves_against_per_call_config_dir(tmp_path):
    _write_universe_model(
        tmp_path,
        "strategy: XDM\nuniverse_file: universe.csv\ndefensive_tickers: DEF\n"
        "indicators: LBP\nlbp_lengths: 1\nlbp_units: M\nlbp_weights: 100\n",
    )
    store = ModelStore()  # constructed on the engine config root

    model = store.load("MODEL", config_dir=tmp_path)

    assert model.offensive_tickers == [_member("MEMBER", (date(2021, 1, 1), None))]


def test_model_store_missing_universe_file_fails_fast(tmp_path):
    store = _write_universe_model(
        tmp_path,
        "strategy: XDM\nuniverse_file: missing.csv\ndefensive_tickers: DEF\n"
        "indicators: LBP\nlbp_lengths: 1\nlbp_units: M\nlbp_weights: 100\n",
    )

    with pytest.raises(ModelError, match="not found"):
        store.load("MODEL")


def test_shipped_models_hydrate_membership_roles_and_implicit_weights():
    store = ModelStore()
    taa = store.load("Universe-Demo")
    benchmark = store.load("Universe-Demo-EW")
    assert taa.offensive_tickers
    assert all(config.membership is not None for config in taa.offensive_tickers)
    assert benchmark.portfolio_config is not None
    assert benchmark.portfolio_config.weights == []
    assert all(config.membership is not None for config in benchmark.tickers)


def test_universe_owned_roles_and_implicit_weights_cannot_be_overridden():
    store = ModelStore()
    taa = store.load("Universe-Demo")
    benchmark = store.load("Universe-Demo-EW")
    with pytest.raises(ValueError, match="offensive_tickers.*universe_file"):
        _apply_overrides(taa, {"offensive_tickers": ["SPY"]}, store)
    with pytest.raises(ValueError, match="portfolio_weights.*universe_file"):
        _apply_overrides(benchmark, {"portfolio_weights": [100]}, store)


def test_portfolio_weights_override_still_works_for_static_portfolio():
    model = Model(
        "M",
        "test",
        "PORTFOLIO",
        tickers=[TickerConfig("A", "YF"), TickerConfig("B", "YF")],
        portfolio_config=PortfolioConfig(weights=[50, 50]),
    )

    result = _apply_overrides(model, {"portfolio_weights": [60, 40]}, ModelStore())

    assert result.portfolio_config == PortfolioConfig(weights=[60, 40])


def test_membership_is_part_of_the_pricedata_cache_key():
    first = Model(
        "M1",
        "test",
        "XDM",
        offensive_tickers=[_member("A", (date(2020, 1, 1), None))],
    )
    second = Model(
        "M2",
        "test",
        "XDM",
        offensive_tickers=[_member("A", (date(2021, 1, 1), None))],
    )

    assert _pricedata_key(first) != _pricedata_key(second)


def test_membership_mask_handles_gap_and_open_reentry():
    index = pd.date_range("2020-01-01", "2022-01-02", freq="D")
    mask = _membership_mask(
        index,
        (
            (date(2020, 1, 1), date(2020, 12, 31)),
            (date(2022, 1, 1), None),
        ),
    )
    assert bool(mask.loc["2020-06-01"])
    assert not bool(mask.loc["2021-06-01"])
    assert bool(mask.loc["2022-01-02"])


def test_partial_candidates_use_membership_at_the_canonical_anchor():
    anchor = pd.Timestamp("2021-01-29")
    inactive = _member("OLD", (date(2020, 1, 1), date(2020, 12, 31)))
    active = _member("LIVE", (date(2021, 1, 1), None))
    model = Model("M", "test", "XDM", offensive_tickers=[inactive, active])
    availability = pd.DataFrame(
        {"OLD": [False], "LIVE": [False]}, index=pd.DatetimeIndex([anchor])
    )

    assert _partial_candidates(
        availability, [inactive, active], model, anchor, frozenset()
    ) == ["LIVE"]


def test_indicator_projection_switch_is_model_scoped():
    labels = pd.DatetimeIndex(["2021-01-01"])
    scores = pd.DataFrame({"OLD": [1.0], "RF": [0.1]}, index=labels)
    availability = pd.DataFrame(
        {"OLD": [True, False], "RF": [True, False]},
        index=pd.DatetimeIndex(["2020-12-31", "2021-01-01"]),
    )
    calendar = pd.DatetimeIndex(["2020-12-31"])

    static = IndicatorLayer._apply_availability(scores, availability)
    canonical = IndicatorLayer._apply_availability(
        scores,
        availability,
        trading_calendar=calendar,
        canonical_projection=True,
    )
    assert static.isna().all().all()
    assert canonical.equals(scores)


def test_membership_indicator_compute_uses_one_canonical_boundary_snapshot(
    monkeypatch,
):
    label = pd.Timestamp("2021-01-01")
    calendar = pd.DatetimeIndex(["2020-12-30", "2020-12-31"])
    raw_index = calendar.append(pd.DatetimeIndex([label]))
    columns = ["OLD", "NEW", "GONE", "RF", "DEF"]
    frame = pd.DataFrame(100.0, index=raw_index, columns=columns)
    availability = pd.DataFrame(False, index=raw_index, columns=columns)
    availability.loc["2020-12-30", ["OLD", "GONE", "RF", "DEF"]] = True
    availability.loc["2020-12-31", ["OLD", "RF", "DEF"]] = True
    prices = PriceData(
        prices=frame,
        returns=frame.pct_change(),
        availability=availability,
        date_range=(date(2020, 12, 30), date(2021, 1, 1)),
        tickers=columns,
        source_frequencies={ticker: "D" for ticker in columns},
        trading_calendar=calendar,
    )
    model = Model(
        "M",
        "test",
        "XDM",
        offensive_tickers=[
            _member("OLD", (date(2020, 1, 1), date(2020, 12, 31))),
            _member("NEW", (date(2021, 1, 1), None)),
            _member("GONE", (date(2020, 1, 1), date(2020, 12, 31))),
        ],
        defensive_tickers=[TickerConfig("DEF", "YF")],
        risk_free_ticker=TickerConfig("RF", "YF"),
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
        ),
    )

    def fake_lbp(**kwargs):
        universe = kwargs["universe"].value
        values = {
            "possession": {"OLD": [0.5], "NEW": [0.8], "GONE": [0.7], "RF": [0.1]},
            "offensive": {"OLD": [0.5], "NEW": [0.8], "GONE": [0.7]},
            "defensive": {"DEF": [0.2]},
        }
        return pd.DataFrame(values[universe], index=pd.DatetimeIndex([label]))

    monkeypatch.setattr(indicators_module, "compute_lbp", fake_lbp)

    result = IndicatorLayer().compute(prices, model)
    possession = result.by_universe["possession"].xs("lbp_score", axis=1, level=1)
    offensive = result.by_universe["offensive"].xs("lbp_score", axis=1, level=1)
    defensive = result.by_universe["defensive"].xs("lbp_score", axis=1, level=1)

    assert possession.loc[label, "OLD"] > possession.loc[label, "RF"]
    assert pd.isna(possession.loc[label, "NEW"])
    assert pd.isna(possession.loc[label, "GONE"])
    assert offensive.loc[label, "OLD"] == 0.5
    assert pd.isna(offensive.loc[label, "NEW"])
    assert pd.isna(offensive.loc[label, "GONE"])
    assert defensive.loc[label, "DEF"] == 0.2
    signals = SignalLayer().compute(result, model)
    assert signals.by_universe["possession"].loc[label, "next_possession"] == (
        "offensive"
    )


def test_membership_free_intervening_noncanonical_row_keeps_legacy_ffill():
    label = pd.Timestamp("2021-01-15")
    scores = pd.DataFrame({"A": [1.0]}, index=pd.DatetimeIndex([label]))
    availability = pd.DataFrame(
        {"A": [True, False]},
        index=pd.DatetimeIndex(["2020-12-31", "2021-01-10"]),
    )

    result = IndicatorLayer._apply_availability(
        scores,
        availability,
        trading_calendar=pd.DatetimeIndex(["2020-12-31"]),
        canonical_projection=False,
    )

    assert pd.isna(result.loc[label, "A"])


def test_membership_portfolio_uses_prior_canonical_snapshot_and_transitions():
    index = pd.DatetimeIndex(["2021-01-01", "2021-01-08", "2021-01-15"])
    calendar = pd.DatetimeIndex(["2020-12-31", "2021-01-08", "2021-01-15"])
    availability = pd.DataFrame(
        {
            "OLD": [True, False, False],
            "NEW": [False, True, True],
        },
        index=calendar,
    )
    frame = pd.DataFrame(100.0, index=calendar, columns=["OLD", "NEW"])
    prices = PriceData(
        prices=frame,
        returns=frame.pct_change(),
        availability=availability,
        date_range=(date(2020, 12, 31), date(2021, 1, 15)),
        tickers=["OLD", "NEW"],
        source_frequencies={"OLD": "D", "NEW": "D"},
        trading_calendar=calendar,
    )
    eligibility = _membership_eligibility(["OLD", "NEW"], index, prices)
    assert eligibility.loc["2021-01-08"].tolist() == [True, False]
    assert eligibility.loc["2021-01-15"].tolist() == [False, True]

    returns = pd.DataFrame(0.0, index=index, columns=["OLD", "NEW"])
    rows = _membership_weight_rows(returns, ["OLD", "NEW"], {index[0]}, eligibility)
    assert rows[1] == [1.0, 0.0]
    assert rows[2] == [0.0, 1.0]


def test_membership_drift_freezes_only_the_ticker_with_a_nan_return():
    index = pd.date_range("2020-01-31", periods=2, freq="ME")
    returns = pd.DataFrame({"A": [1.0, 0.0], "B": [np.nan, 0.0]}, index=index)
    eligibility = pd.DataFrame(True, index=index, columns=["A", "B"])

    rows = _membership_weight_rows(returns, ["A", "B"], {index[0]}, eligibility)

    assert np.allclose(rows[1], [2.0 / 3.0, 1.0 / 3.0])


def test_membership_weights_recover_immediately_after_empty_period():
    index = pd.date_range("2020-01-31", periods=2, freq="ME")
    returns = pd.DataFrame(0.0, index=index, columns=["A", "B"])
    eligibility = pd.DataFrame(
        [[False, False], [True, True]], index=index, columns=["A", "B"]
    )

    rows = _membership_weight_rows(returns, ["A", "B"], set(), eligibility)

    assert np.isnan(rows[0]).all()
    assert rows[1] == [0.5, 0.5]


def test_monthly_year_boundary_uses_old_universe_for_boundary_period():
    periods = pd.DatetimeIndex(["2020-12-31", "2021-01-31", "2021-02-28"])
    calendar = pd.DatetimeIndex(["2020-12-31", "2021-01-29", "2021-02-26"])
    availability = pd.DataFrame(
        {"OLD": [True, False, False], "NEW": [False, True, True]}, index=calendar
    )
    frame = pd.DataFrame(100.0, index=calendar, columns=["OLD", "NEW"])
    prices = PriceData(
        prices=frame,
        returns=frame.pct_change(),
        availability=availability,
        date_range=(date(2020, 12, 31), date(2021, 2, 28)),
        tickers=["OLD", "NEW"],
        source_frequencies={"OLD": "D", "NEW": "D"},
        trading_calendar=calendar,
    )

    eligibility = _membership_eligibility(["OLD", "NEW"], periods, prices)

    assert eligibility.loc["2021-01-31"].tolist() == [True, False]
    assert eligibility.loc["2021-02-28"].tolist() == [False, True]


@pytest.mark.parametrize("rebalance_frequency", ["QE", "YE"])
def test_quarterly_taa_and_membership_portfolio_rotate_on_same_period(
    rebalance_frequency,
):
    periods = pd.DatetimeIndex(["2020-12-31", "2021-03-31", "2021-06-30", "2021-09-30"])
    availability = pd.DataFrame(
        {
            "OLD": [True, False, False, False],
            "NEW": [False, True, True, True],
        },
        index=periods,
    )
    frame = pd.DataFrame(100.0, index=periods, columns=["OLD", "NEW"])
    prices = PriceData(
        prices=frame,
        returns=frame.pct_change(),
        availability=availability,
        date_range=(date(2020, 12, 31), date(2021, 9, 30)),
        tickers=["OLD", "NEW"],
        source_frequencies={"OLD": "D", "NEW": "D"},
        trading_calendar=periods,
    )
    taa_model = Model(
        "TAA",
        "test",
        "XDM",
        offensive_tickers=[
            _member("OLD", (date(2020, 1, 1), date(2020, 12, 31))),
            _member("NEW", (date(2021, 1, 1), None)),
        ],
    )
    decisions = DecisionData(
        decisions=pd.DataFrame(index=periods),
        final_assets=pd.DataFrame(
            {"final_asset_1": ["OLD", "NEW", "NEW", "NEW"]}, index=periods
        ),
        universe_assets={},
        final_possession=pd.Series("offensive", index=periods),
        trading_frequency="QE",
    )
    taa = AllocationLayer().compute(decisions, taa_model).weights
    ew_model = Model(
        "EW",
        "test",
        "PORTFOLIO",
        start_date=date(2020, 12, 31),
        end_date=date(2021, 9, 30),
        trading_frequency="QE",
        tickers=[
            _member("OLD", (date(2020, 1, 1), date(2020, 12, 31))),
            _member("NEW", (date(2021, 1, 1), None)),
        ],
        portfolio_config=PortfolioConfig(
            weights=[], rebalance_frequency=rebalance_frequency
        ),
    )
    allocation = _build_portfolio_allocation(
        ["OLD", "NEW"], [], periods, ew_model, prices
    )
    assert allocation.closing_weights is None
    ew = allocation.weights

    assert taa.loc[periods[1] :, ["OLD", "NEW"]].equals(ew.iloc[1:])


def test_decision_falls_back_and_records_audit():
    index = pd.DatetimeIndex(["2020-01-31"])
    signals = SignalData(
        by_universe={
            "possession": pd.DataFrame({"next_possession": ["offensive"]}, index=index),
            "offensive": pd.DataFrame({"next_asset_1": [None]}, index=index),
            "defensive": pd.DataFrame({"next_asset_1": ["BOND"]}, index=index),
        },
        trading_frequency="ME",
    )
    model = Model(
        "M",
        "test",
        "XDM",
        num_assets=1,
        offensive_tickers=[_member("A", (date(2020, 1, 1), None))],
    )
    result = DecisionLayer().compute(signals, model)
    assert result.final_possession.iloc[0] == "defensive"
    assert result.final_assets.iloc[0, 0] == "BOND"
    assert result.decisions.iloc[0].to_dict() == {
        "signal_reason": DecisionReason.BEST_ASSET.value,
        "final_reason": DecisionReason.PUNT.value,
        "overridden": True,
        "override_cause": "no_eligible_offensive",
    }


def test_decision_fallback_checks_all_defensive_slots():
    index = pd.DatetimeIndex(["2020-01-31"])
    signals = SignalData(
        by_universe={
            "possession": pd.DataFrame({"next_possession": ["offensive"]}, index=index),
            "offensive": pd.DataFrame({"next_asset_1": [None]}, index=index),
            "defensive": pd.DataFrame(
                {
                    "next_asset_1": [None],
                    "next_asset_2": ["BOND"],
                    "next_asset_3": [None],
                },
                index=index,
            ),
        },
        trading_frequency="ME",
    )
    model = Model(
        "M",
        "test",
        "XDM",
        num_assets=1,
        num_defensive_assets=3,
        offensive_tickers=[_member("A", (date(2020, 1, 1), None))],
    )

    result = DecisionLayer().compute(signals, model)

    assert result.final_possession.iloc[0] == "defensive"
    assert result.final_assets.iloc[0].tolist() == [None, "BOND", None]


def test_decision_fallback_is_scoped_to_membership_models():
    index = pd.DatetimeIndex(["2020-01-31"])
    signals = SignalData(
        by_universe={
            "possession": pd.DataFrame({"next_possession": ["offensive"]}, index=index),
            "offensive": pd.DataFrame({"next_asset_1": [None]}, index=index),
            "defensive": pd.DataFrame({"next_asset_1": ["BOND"]}, index=index),
        },
        trading_frequency="ME",
    )
    result = DecisionLayer().compute(signals, Model("M", "test", "XDM", num_assets=1))
    assert result.final_possession.iloc[0] == "offensive"
    assert pd.isna(result.final_assets.iloc[0, 0])
    assert result.decisions.iloc[0].to_dict() == {
        "signal_reason": DecisionReason.BEST_ASSET.value,
        "final_reason": DecisionReason.BEST_ASSET.value,
        "overridden": False,
        "override_cause": None,
    }


def test_decision_layer_handles_zero_period_signals():
    index = pd.DatetimeIndex([])
    signals = SignalData(
        by_universe={
            "possession": pd.DataFrame({"next_possession": []}, index=index),
            "offensive": pd.DataFrame({"next_asset_1": []}, index=index),
            "defensive": pd.DataFrame({"next_asset_1": []}, index=index),
        },
        trading_frequency="ME",
    )
    result = DecisionLayer().compute(signals, Model("M", "test", "XDM", num_assets=1))
    assert result.decisions.empty
    assert result.final_assets.empty


def test_decision_fallback_warning_is_aggregated_and_warmup_is_untouched(caplog):
    index = pd.date_range("2020-01-31", periods=4, freq="ME")
    signals = SignalData(
        by_universe={
            "possession": pd.DataFrame(
                {"next_possession": [None, "offensive", "offensive", "offensive"]},
                index=index,
            ),
            "offensive": pd.DataFrame(
                {"next_asset_1": [None, None, "A", None]}, index=index
            ),
            "defensive": pd.DataFrame(
                {"next_asset_1": [None, "BOND", "BOND", "BOND"]}, index=index
            ),
        },
        trading_frequency="ME",
    )
    membership_model = Model(
        "M",
        "test",
        "XDM",
        offensive_tickers=[_member("A", (date(2020, 1, 1), None))],
    )
    with caplog.at_level(logging.WARNING, logger="tassall.decisions.decisions"):
        result = DecisionLayer().compute(signals, membership_model)

    assert result.decisions.iloc[0].isna().all()
    assert result.final_possession.iloc[2] == "offensive"
    assert result.final_assets.iloc[2, 0] == "A"
    assert caplog.text.count("Decision fallback:") == 1
    assert "2 period(s)" in caplog.text
    assert "2020-02-29 to 2020-04-30" in caplog.text


def test_coverage_is_per_membership_segment_and_partial_precedence_is_local():
    calendar = pd.date_range("2020-01-01", "2022-01-10", freq="D")
    values = pd.Series(np.nan, index=calendar)
    values.loc["2020-01-01":"2020-01-05"] = 1.0
    values.loc["2022-01-01":"2022-01-10"] = 1.0
    model = Model(
        "M",
        "test",
        "XDM",
        start_date=date(2020, 1, 1),
        end_date=date(2022, 1, 10),
        trading_frequency="D",
        offensive_tickers=[
            _member(
                "A",
                (date(2020, 1, 1), date(2020, 1, 10)),
                (date(2022, 1, 1), None),
            )
        ],
    )
    gaps = _check_coverage(
        pd.DataFrame({"A": values}), model, trading_calendar=calendar
    )
    assert [(gap.window_start, gap.window_end) for gap in gaps] == [
        (date(2020, 1, 1), date(2020, 1, 10))
    ]
    assert gaps[0].membership_explained is True


def _coverage_model(
    windows: tuple[tuple[date, date | None], ...],
    *,
    start: date = date(2020, 1, 1),
    end: date = date(2020, 1, 31),
    frequency: str = "D",
) -> Model:
    return Model(
        "M",
        "test",
        "XDM",
        start_date=start,
        end_date=end,
        trading_frequency=frequency,
        offensive_tickers=[_member("A", *windows)],
    )


def test_significant_nan_run_inside_membership_still_raises():
    calendar = pd.date_range("2020-01-01", "2020-01-10", freq="D")
    values = pd.Series(1.0, index=calendar)
    values.loc["2020-01-04":"2020-01-07"] = np.nan
    model = _coverage_model(((date(2020, 1, 1), None),), end=date(2020, 1, 10))

    with pytest.raises(DataCoverageError, match="internal data gap"):
        _check_coverage(pd.DataFrame({"A": values}), model, trading_calendar=calendar)


def test_closed_membership_segment_trailing_gap_is_explained():
    calendar = pd.date_range("2020-01-01", "2020-01-20", freq="D")
    values = pd.Series(np.nan, index=calendar)
    values.loc[:"2020-01-10"] = 1.0
    model = _coverage_model(
        ((date(2020, 1, 1), date(2020, 1, 20)),),
        end=date(2020, 1, 20),
    )

    gaps = _check_coverage(
        pd.DataFrame({"A": values}), model, trading_calendar=calendar
    )

    assert len(gaps) == 1
    assert gaps[0].membership_explained is True


def test_open_membership_segment_lag_is_unexplained_on_open_run():
    calendar = pd.date_range("2020-01-01", "2020-01-31", freq="D")
    stale = pd.Series(np.nan, index=calendar)
    stale.loc[:"2020-01-20"] = 1.0
    fresh = pd.Series(1.0, index=calendar)
    model = _coverage_model(((date(2020, 1, 1), None),))
    model.open_run = True
    model.offensive_tickers.append(_member("FRESH", (date(2020, 1, 1), None)))

    gaps = _check_coverage(
        pd.DataFrame({"A": stale, "FRESH": fresh}),
        model,
        trading_calendar=calendar,
    )

    assert len(gaps) == 1
    assert gaps[0].ticker == "A"
    assert gaps[0].membership_explained is False


def test_open_membership_segment_lag_is_unexplained_on_closed_run():
    calendar = pd.date_range("2020-01-01", "2020-01-31", freq="D")
    values = pd.Series(np.nan, index=calendar)
    values.loc[:"2020-01-20"] = 1.0
    model = _coverage_model(((date(2020, 1, 1), None),))

    gaps = _check_coverage(
        pd.DataFrame({"A": values}), model, trading_calendar=calendar
    )

    assert len(gaps) == 1
    assert gaps[0].membership_explained is False


def test_wholly_future_member_has_no_coverage_gap():
    calendar = pd.date_range("2020-01-01", "2020-01-31", freq="D")
    model = _coverage_model(((date(2021, 1, 1), None),))

    assert (
        _check_coverage(
            pd.DataFrame({"A": np.nan}, index=calendar),
            model,
            trading_calendar=calendar,
        )
        == []
    )


def test_all_nan_membership_segment_uses_segment_start_fallback_bounds():
    calendar = pd.date_range("2020-01-01", "2020-01-31", freq="D")
    model = _coverage_model(((date(2020, 1, 10), date(2020, 1, 20)),))

    gap = _check_coverage(
        pd.DataFrame({"A": np.nan}, index=calendar),
        model,
        trading_calendar=calendar,
    )[0]

    assert (gap.data_start, gap.data_end) == (date(2020, 1, 10), date(2020, 1, 10))
    assert (gap.window_start, gap.window_end) == (
        date(2020, 1, 10),
        date(2020, 1, 20),
    )
    assert gap.membership_explained is False


def test_membership_end_after_last_canonical_holiday_row_is_covered():
    calendar = pd.bdate_range("2021-12-20", "2021-12-31")
    model = _coverage_model(
        ((date(2021, 12, 20), date(2022, 1, 2)),),
        start=date(2021, 12, 20),
        end=date(2022, 1, 2),
    )
    values = pd.Series(1.0, index=calendar)

    assert (
        _check_coverage(pd.DataFrame({"A": values}), model, trading_calendar=calendar)
        == []
    )


def test_historical_trailing_gap_does_not_hide_current_partial_gap():
    calendar = pd.date_range("2020-01-01", "2020-12-31", freq="D")
    a = pd.Series(np.nan, index=calendar)
    a.loc["2020-01-01"] = 1.0
    a.loc["2020-12-01":"2020-12-30"] = 1.0
    fresh = pd.Series(1.0, index=calendar)
    model = Model(
        "M",
        "test",
        "XDM",
        start_date=date(2020, 1, 1),
        end_date=date(2020, 12, 31),
        trading_frequency="ME",
        offensive_tickers=[
            _member(
                "A",
                (date(2020, 1, 1), date(2020, 3, 31)),
                (date(2020, 12, 1), None),
            ),
            _member("FRESH", (date(2020, 1, 1), None)),
        ],
    )
    availability = pd.DataFrame({"A": a.notna(), "FRESH": fresh.notna()})
    gaps = _check_coverage(
        pd.DataFrame({"A": a, "FRESH": fresh}),
        model,
        trading_calendar=calendar,
    )

    result = _append_partial_last_row_gaps(
        gaps,
        availability,
        calendar,
        model.offensive_tickers,
        model,
    )

    assert [(gap.gap_type, gap.window_end) for gap in result if gap.ticker == "A"] == [
        ("trailing", date(2020, 3, 31)),
        ("partial", date(2020, 12, 31)),
    ]


def test_trailing_gap_reaching_anchor_suppresses_partial_gap():
    anchor = date(2020, 12, 31)
    calendar = pd.DatetimeIndex([pd.Timestamp(anchor)])
    model = _coverage_model(((date(2020, 1, 1), None),), end=anchor)
    availability = pd.DataFrame({"A": [False], "FRESH": [True]}, index=calendar)
    model.offensive_tickers.append(_member("FRESH", (date(2020, 1, 1), None)))
    trailing = CoverageGap(
        "A",
        "trailing",
        date(2020, 1, 1),
        date(2020, 12, 30),
        date(2020, 1, 1),
        anchor,
    )

    result = _append_partial_last_row_gaps(
        [trailing],
        availability,
        calendar,
        model.offensive_tickers,
        model,
    )

    assert result == [trailing]


def _membership_indicators(
    index: pd.DatetimeIndex, offensive: list[float]
) -> IndicatorData:
    def frame(ticker: str, values: list[float]) -> pd.DataFrame:
        result = pd.DataFrame({ticker: values}, index=index)
        result.columns = pd.MultiIndex.from_tuples(
            [(ticker, "lbp_score")], names=["ticker", "indicator"]
        )
        return result

    return IndicatorData(
        by_universe={
            "possession": frame("A", offensive),
            "offensive": frame("A", offensive),
            "defensive": frame("DEF", [1.0] * len(index)),
        },
        trading_frequency="ME",
    )


@pytest.mark.parametrize(
    ("windows", "scores", "expected"),
    [
        (((date(2020, 3, 1), None),), [np.nan, np.nan, 1.0, 1.0], []),
        (
            ((date(2020, 3, 1), None),),
            [np.nan, np.nan, np.nan, 1.0],
            [AssetLeadingShortfall("A", "offensive", 1, membership_explained=True)],
        ),
        # Aggregate re-entry rule: the later usable segment explains the shortfall.
        (
            (
                (date(2020, 1, 1), date(2020, 1, 31)),
                (date(2020, 4, 1), None),
            ),
            [np.nan, np.nan, np.nan, 1.0],
            [AssetLeadingShortfall("A", "offensive", 1, membership_explained=True)],
        ),
    ],
)
def test_leading_shortfall_counts_only_membership_periods(windows, scores, expected):
    index = pd.date_range("2020-01-31", periods=4, freq="ME")
    model = Model(
        "M",
        "test",
        "XDM",
        offensive_tickers=[_member("A", *windows)],
        defensive_tickers=[TickerConfig("DEF", "YF")],
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
        ),
    )

    actual = _leading_asset_shortfalls(
        model, _membership_indicators(index, scores), pd.DataFrame(), index
    )

    assert actual == expected


def test_membership_leading_shortfall_never_usable_stays_unexplained():
    index = pd.date_range("2020-01-31", periods=4, freq="ME")
    model = Model(
        "M",
        "test",
        "XDM",
        offensive_tickers=[_member("A", (date(2020, 1, 1), None))],
        defensive_tickers=[TickerConfig("DEF", "YF")],
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
        ),
    )

    actual = _leading_asset_shortfalls(
        model,
        _membership_indicators(index, [np.nan] * len(index)),
        pd.DataFrame(),
        index,
    )

    assert actual == [AssetLeadingShortfall("A", "offensive", 4)]


def test_absent_membership_score_column_stays_unexplained():
    index = pd.date_range("2020-01-31", periods=4, freq="ME")
    model = Model(
        "M",
        "test",
        "XDM",
        offensive_tickers=[_member("MISSING", (date(2020, 1, 1), None))],
        defensive_tickers=[TickerConfig("DEF", "YF")],
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
        ),
    )

    actual = _leading_asset_shortfalls(
        model,
        _membership_indicators(index, [1.0] * len(index)),
        pd.DataFrame(),
        index,
    )

    assert actual == [AssetLeadingShortfall("MISSING", "offensive", 4)]


def test_screened_universe_member_can_leave_and_reenter(tmp_path):
    store = _write_universe_model(
        tmp_path,
        "strategy: XDM\nuniverse_file: universe.csv\ndefensive_tickers: DEF\n"
        "indicators: LBP\nlbp_lengths: 1\nlbp_units: M\nlbp_weights: 100\n"
        "period_loss_threshold: 10\n",
        "2020-12-31,A\n2021-01-31,B\n2021-02-28,A\n",
    )
    model = store.load("MODEL")
    members = {tc.ticker: tc.membership for tc in model.offensive_tickers}
    assert model.period_loss_threshold == 10
    assert members["A"] == (
        (date(2021, 1, 1), date(2021, 1, 31)),
        (date(2021, 3, 1), None),
    )
