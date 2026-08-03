"""Tests for the explicit FRED series conversion and CPI backfill paths."""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import Model, TickerConfig
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.market_data import MarketData
from tassall.market_data.sources.fredapi_source import FredApiSource


def _source_with_series(series_by_ticker: dict[str, pd.Series | None]) -> FredApiSource:
    source = object.__new__(FredApiSource)
    source.api_key = "test-key"
    source._client = MagicMock()
    source._client.get_series.side_effect = lambda ticker, **_: series_by_ticker[ticker]
    return source


@pytest.mark.parametrize("ticker", ["CPIAUCSL", "CPIAUCNS"])
def test_cpi_level_passthrough_uses_canonical_schema(ticker: str) -> None:
    levels = pd.Series(
        [300.0, 305.0, 310.0],
        index=pd.to_datetime(["2025-01-01", "2025-02-01", "2025-03-01"]),
    )
    source = _source_with_series({ticker: levels})

    result = source.fetch(ticker)

    assert list(result.columns) == FredApiSource.COLUMN_ORDER
    assert result.index.equals(pd.date_range("2025-01-31", periods=3, freq="ME"))
    assert np.allclose(result["adj_close"].to_numpy(), levels.to_numpy())
    assert np.allclose(result["close"].to_numpy(), levels.to_numpy())
    assert result[["open", "high", "low"]].isna().all().all()
    assert (result["volume"] == 0).all()
    assert (result["ticker"] == ticker).all()


def test_cpi_level_fills_missing_month() -> None:
    levels = pd.Series(
        [300.0, 310.0],
        index=pd.to_datetime(["2025-01-01", "2025-03-01"]),
    )
    source = _source_with_series({"CPIAUCSL": levels})

    result = source.fetch("CPIAUCSL")

    expected_index = pd.date_range("2025-01-31", periods=3, freq="ME")
    assert result.index.equals(expected_index)
    assert np.allclose(result["adj_close"].to_numpy(), [300.0, 300.0, 310.0])


@pytest.mark.parametrize("series", [None, pd.Series(dtype=float)])
def test_cpi_empty_response_raises_value_error(series: pd.Series | None) -> None:
    source = _source_with_series({"CPIAUCSL": series})

    with pytest.raises(ValueError, match="FRED returned no data.*CPIAUCSL"):
        source.fetch("CPIAUCSL")


def test_frequency_is_reported_per_ticker() -> None:
    source = _source_with_series({})

    assert source.frequency_for("CPIAUCSL") == "ME"
    assert source.frequency_for("CPIAUCNS") == "ME"
    assert source.frequency_for("DTB3") == "D"


def test_dtb3_conversion_regression() -> None:
    rates = pd.Series(
        [5.0, 5.0],
        index=pd.to_datetime(["2025-01-02", "2025-01-03"]),
    )
    source = _source_with_series({"DTB3": rates})

    result = source.fetch("DTB3")

    discount_rate = 0.05
    add_on = discount_rate / (1 - discount_rate * 91 / 360)
    daily_hpr = (1 + add_on) ** (1 / 365) - 1
    expected = np.cumprod([1 + daily_hpr, 1 + daily_hpr])
    assert np.allclose(result["adj_close"].to_numpy(), expected)
    assert list(result.columns) == FredApiSource.COLUMN_ORDER


def test_unknown_series_raises_not_implemented() -> None:
    source = _source_with_series({})

    with pytest.raises(NotImplementedError, match="explicit conversion.*'GDP'"):
        source._fetch_raw("GDP")


def test_cpi_chain_splices_at_month_end_without_snap(tmp_path) -> None:
    primary_index = pd.date_range("1947-01-01", "1947-03-01", freq="MS")
    backfill_index = pd.date_range("1913-01-01", "1947-03-01", freq="MS")
    primary = pd.Series([100.0, 101.0, 102.0], index=primary_index)
    backfill = pd.Series(
        10.0 + np.arange(len(backfill_index), dtype=float) * 0.01,
        index=backfill_index,
    )
    source = _source_with_series({"CPIAUCSL": primary, "CPIAUCNS": backfill})
    registry = {"FRED": source}
    chain = TickerConfig(
        ticker="CPIAUCSL",
        source="FRED",
        backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"),
    )
    model = Model(
        name="CPI-CHAIN",
        description="Synthetic CPI chain",
        strategy="ASSET",
        source="FRED",
        tickers=[chain],
        risk_free_ticker=chain,
        benchmark_ticker=chain,
        inflation_ticker=chain,
        start_date=date(1913, 1, 1),
        end_date=date(1947, 3, 31),
    )
    market_data = MarketData(
        fetcher=Fetcher(registry=registry, cache_dir=tmp_path),
        registry=registry,
    )

    with patch("tassall.market_data.fetcher.snap_month_end_to_business_day") as snap:
        result = market_data.fetch(model)

    snap.assert_not_called()
    assert result.tickers == ["CPIAUCSL"]
    assert result.observation_bounds["CPIAUCSL"] == (
        pd.Timestamp("1913-01-31"),
        pd.Timestamp("1947-03-31"),
    )
    assert result.prices.index.min() == pd.Timestamp("1913-01-31")
    boundary_return = result.prices["CPIAUCSL"].pct_change().loc["1947-01-31"]
    expected_boundary = backfill.loc["1947-01-01"] / backfill.loc["1946-12-01"] - 1
    assert np.allclose(boundary_return, expected_boundary)
