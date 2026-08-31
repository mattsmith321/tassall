"""Partial terminal-row coverage detection tests for issue #291."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from unittest.mock import MagicMock

import pandas as pd
import pytest

from tassall.contracts import LbpConfig, Model, TaaConfig, TickerConfig
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.market_data import (
    MarketData,
    _check_coverage,
    _detect_partial_last_row,
)
from tests.conftest import make_daily_prices


def _tc(
    ticker: str,
    source: str = "YF",
    *,
    valid_from: date | None = None,
    valid_to: date | None = None,
) -> TickerConfig:
    return TickerConfig(ticker, source, valid_from=valid_from, valid_to=valid_to)


def _model(*, frequency: str = "ME") -> Model:
    units = ["W"] if frequency.startswith("W") else ["M"]
    return Model(
        name="PARTIAL",
        description="partial coverage fixture",
        strategy="XDM",
        start_date=date(2020, 1, 1),
        end_date=date(2020, 1, 31),
        trading_frequency=frequency,
        offensive_tickers=[_tc("FRESH"), _tc("STALE")],
        defensive_tickers=[_tc("DEF")],
        risk_free_ticker=_tc("RF"),
        benchmark_ticker=_tc("BM"),
        inflation_ticker=_tc("CPI"),
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[1], units=units, weights=[100])
        ),
    )


def _availability(
    *, fresh: bool = True, stale: bool = False, stale_has_history: bool = True
) -> tuple[pd.DataFrame, pd.DatetimeIndex]:
    index = pd.DatetimeIndex(["2019-12-31", "2020-01-30", "2020-01-31", "2020-02-01"])
    stale_values = [True, stale_has_history, stale, True]
    frame = pd.DataFrame(
        {
            "FRESH": [True, True, fresh, False],
            "STALE": stale_values,
            "DEF": True,
            "RF": True,
            "BM": [True, True, False, True],
        },
        index=index,
    )
    calendar = pd.DatetimeIndex(["2020-01-30", "2020-01-31"])
    return frame, calendar


def _configs(model: Model) -> list[TickerConfig]:
    return [
        *model.offensive_tickers,
        *model.defensive_tickers,
        model.risk_free_ticker,
        model.benchmark_ticker,
        model.inflation_ticker,
    ]


def test_split_field_emits_ordered_partial_gap_with_canonical_bounds() -> None:
    model = _model()
    availability, calendar = _availability()

    gaps = _detect_partial_last_row(availability, calendar, _configs(model), model)

    assert [(gap.ticker, gap.gap_type) for gap in gaps] == [("STALE", "partial")]
    assert gaps[0].data_start == date(2020, 1, 30)
    assert gaps[0].data_end == date(2020, 1, 30)
    assert gaps[0].window_end == date(2020, 1, 31)


@pytest.mark.parametrize(
    ("fresh", "stale"),
    [(True, True), (False, False)],
    ids=["all-fresh", "all-stale"],
)
def test_uniform_terminal_field_emits_nothing(fresh: bool, stale: bool) -> None:
    model = _model()
    availability, calendar = _availability(fresh=fresh, stale=stale)
    if not fresh and not stale:
        availability.loc[pd.Timestamp("2020-01-31"), "DEF"] = False

    assert (
        _detect_partial_last_row(availability, calendar, _configs(model), model) == []
    )


@pytest.mark.parametrize(
    "replacement",
    [
        _tc("STALE", valid_to=date(2020, 1, 30)),
        _tc("STALE", valid_from=date(2020, 2, 1)),
    ],
    ids=["retired", "not-yet-active"],
)
def test_config_intended_absence_is_excluded(replacement: TickerConfig) -> None:
    model = _model()
    model.offensive_tickers[1] = replacement
    availability, calendar = _availability()

    assert (
        _detect_partial_last_row(availability, calendar, _configs(model), model) == []
    )


def test_non_ranked_columns_and_synthetic_exclusions_are_not_flagged() -> None:
    model = _model()
    availability, calendar = _availability(stale=True)
    availability["BM"] = [True, True, False, True]
    model.offensive_tickers.append(_tc("SYNTH", "MODEL"))
    availability["SYNTH"] = [True, True, False, True]

    assert (
        _detect_partial_last_row(
            availability,
            calendar,
            _configs(model),
            model,
            exclude={"SYNTH"},
        )
        == []
    )


def test_trailing_gap_owns_stale_ticker() -> None:
    model = _model()
    availability, calendar = _availability()

    assert (
        _detect_partial_last_row(
            availability,
            calendar,
            _configs(model),
            model,
            trailing_tickers={"STALE"},
        )
        == []
    )


def test_warmup_and_post_anchor_rows_do_not_distort_partial_bounds() -> None:
    model = _model()
    availability, calendar = _availability(stale_has_history=False)

    gaps = _detect_partial_last_row(availability, calendar, _configs(model), model)

    assert len(gaps) == 1
    assert gaps[0].data_start == model.start_date
    assert gaps[0].data_end == model.start_date
    assert gaps[0].window_end == date(2020, 1, 31)


@pytest.mark.parametrize("frequency", ["ME", "W-FRI"])
def test_zero_bounded_availability_uses_in_bounds_fallback(frequency: str) -> None:
    model = _model(frequency=frequency)
    availability, calendar = _availability(stale_has_history=False)

    gap = _detect_partial_last_row(availability, calendar, _configs(model), model)[0]

    assert gap.data_start == model.start_date
    assert gap.data_end == model.start_date
    assert model.start_date <= gap.data_end <= gap.window_end


@pytest.mark.parametrize("frequency", ["ME", "W-FRI"])
def test_same_period_raw_row_cannot_hide_zero_availability_partial(
    frequency: str,
) -> None:
    model = _model(frequency=frequency)
    model.offensive_tickers[1] = _tc("STALE", valid_from=date(2020, 1, 31))
    index = pd.DatetimeIndex(["2020-01-30", "2020-01-31"])
    prices = pd.DataFrame(
        {
            "FRESH": [100.0, 101.0],
            "STALE": [100.0, float("nan")],
            "DEF": [100.0, 101.0],
        },
        index=index,
    )
    availability = prices.notna()
    availability.loc[availability.index < pd.Timestamp("2020-01-31"), "STALE"] = False
    trailing = _check_coverage(prices, model)

    gaps = _detect_partial_last_row(
        availability,
        index,
        _configs(model),
        model,
        trailing_tickers={gap.ticker for gap in trailing if gap.gap_type == "trailing"},
    )

    assert not any(gap.ticker == "STALE" for gap in trailing)
    assert [(gap.ticker, gap.data_start, gap.data_end) for gap in gaps] == [
        ("STALE", model.start_date, model.start_date)
    ]


def test_duplicate_config_resolution_matches_last_entry_wins_mask_rule() -> None:
    model = _model()
    availability, calendar = _availability()
    configs = [
        _tc("STALE", valid_to=date(2020, 1, 30)),
        *_configs(model),
        _tc("STALE", "CSV", valid_to=None),
    ]

    gaps = _detect_partial_last_row(availability, calendar, configs, model)

    assert [gap.ticker for gap in gaps] == ["STALE"]


def _market_data(price_map: dict[str, pd.DataFrame]) -> MarketData:
    fetcher = MagicMock(spec=Fetcher)
    fetcher.fetch.side_effect = lambda config: price_map[config.ticker]
    return MarketData(fetcher=fetcher, registry={})


def _integration_prices() -> dict[str, pd.DataFrame]:
    return {
        "FRESH": make_daily_prices("FRESH", "2019-11-01", "2020-01-31"),
        "STALE": make_daily_prices("STALE", "2019-11-01", "2020-01-30"),
        **{
            ticker: make_daily_prices(ticker, "2019-11-01", "2020-01-31")
            for ticker in ("DEF", "RF", "BM", "CPI")
        },
    }


def test_plain_fetch_emits_partial_and_inner_coverage_gate_suppresses_it() -> None:
    model = _model()
    market_data = _market_data(_integration_prices())

    emitted = market_data.fetch(model)
    suppressed = market_data.fetch(
        replace(model, name="INNER"),
        _emit_coverage=False,
        _use_batch_cache=False,
    )

    assert [gap.ticker for gap in emitted.coverage_gaps] == ["STALE"]
    assert suppressed.coverage_gaps == []


def test_composite_benchmark_keeps_real_partial_detection() -> None:
    model = replace(
        _model(),
        benchmark_ticker=_tc("BENCH", "MODEL"),
    )
    market_data = _market_data(
        {key: value for key, value in _integration_prices().items() if key != "BM"}
    )
    live = pd.DatetimeIndex(["2020-01-31"])

    result = market_data.fetch_composite(
        model,
        {"BENCH": pd.Series([1.0], index=live)},
        {"BENCH": "ME"},
        {"BENCH": live},
    )

    assert [(gap.ticker, gap.gap_type) for gap in result.coverage_gaps] == [
        ("STALE", "partial")
    ]
