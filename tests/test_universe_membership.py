"""Cross-layer regression tests for point-in-time universe membership."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    DecisionReason,
    Model,
    PriceData,
    SignalData,
    TickerConfig,
)
from tassall.decisions.decisions import DecisionLayer
from tassall.indicators.indicators import IndicatorLayer
from tassall.market_data.market_data import _check_coverage, _membership_mask
from tassall.model_store.model_store import ModelStore
from tassall.orchestrator import _apply_overrides
from tassall.strategies.buy_and_hold import (
    _membership_eligibility,
    _membership_weight_rows,
)


def _member(ticker: str, *windows: tuple[date, date | None]) -> TickerConfig:
    return TickerConfig(ticker, "YF", membership=windows)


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
    model = Model("M", "test", "XDM", num_assets=1)
    result = DecisionLayer().compute(signals, model)
    assert result.final_possession.iloc[0] == "defensive"
    assert result.final_assets.iloc[0, 0] == "BOND"
    assert result.decisions.iloc[0].to_dict() == {
        "signal_reason": DecisionReason.BEST_ASSET.value,
        "final_reason": DecisionReason.PUNT.value,
        "overridden": True,
        "override_cause": "no_eligible_offensive",
    }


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
