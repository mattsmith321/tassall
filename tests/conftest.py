"""
tests/conftest.py — Shared pytest fixtures for TASSALL.

Fixtures here are available to all test files without any import statement.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from tassall.contracts import LbpConfig, Model, TaaConfig, TickerConfig

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def make_daily_prices(
    ticker: str,
    start: str,
    end: str,
    start_price: float = 100.0,
    step: float = 1.0,
) -> pd.DataFrame:
    """
    Build a synthetic daily OHLCV+adj_close DataFrame for a single ticker.

    Prices increment by `step` each day starting at `start_price`.
    Intended for use in tests that need a realistic-looking price series
    without network calls.
    """
    idx = pd.date_range(start, end, freq="B")  # business days only
    n = len(idx)
    adj_close = [start_price + i * step for i in range(n)]
    return pd.DataFrame(
        {
            "ticker": ticker,
            "open": adj_close,
            "high": [p + 0.5 for p in adj_close],
            "low": [p - 0.5 for p in adj_close],
            "close": adj_close,
            "volume": [100_000] * n,
            "adj_close": adj_close,
        },
        index=pd.DatetimeIndex(idx, name="date"),
    )


# ---------------------------------------------------------------------------
# Model fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def basic_model() -> Model:
    """
    A minimal valid Model for use across all test files.

    Uses YFinance as the source. Tickers are synthetic — tests that
    need real data should use make_daily_prices() and stub the Fetcher.
    """
    lbp_cfg = LbpConfig(lengths=[12], units=["M"], weights=[100], weighting="PERF")
    return Model(
        name="test_model",
        description="Minimal test model",
        strategy="XDM",
        link=None,
        possession_tickers=[],
        offensive_tickers=[
            TickerConfig(ticker="SPY", source="YF"),
            TickerConfig(ticker="IEF", source="YF"),
        ],
        defensive_tickers=[
            TickerConfig(ticker="BIL", source="YF"),
        ],
        trading_frequency="ME",
        num_assets=1,
        warmup_periods=12,
        indicators=["LBP"],
        taa_config=TaaConfig(default_lbp=lbp_cfg),
        start_date=date(2015, 1, 1),
        end_date=date(2023, 12, 31),
        start_balance=10_000.0,
        risk_free_ticker=TickerConfig(ticker="TB3MS", source="FRED"),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        inflation_ticker=TickerConfig(
            ticker="CPIAUCSL",
            source="FRED",
            backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"),
        ),
        source="YF",
        timestamp_format="%Y%m%d_%H%M%S",
    )
