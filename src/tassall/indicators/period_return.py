"""One-period offensive returns on the model's canonical trading calendar."""

import pandas as pd


def compute_period_return(
    prices: pd.DataFrame,
    tickers: list[str],
    trading_frequency: str,
    trading_calendar: pd.DatetimeIndex | None,
) -> pd.DataFrame:
    """Compare closes in consecutive buckets containing a canonical row."""
    calendar = (
        pd.DatetimeIndex(prices.index) if trading_calendar is None else trading_calendar
    )
    if trading_frequency == "B":
        # Pandas otherwise includes weekend prices in the preceding Friday.
        calendar = calendar[calendar.day_of_week < 5]
    columns = [ticker for ticker in tickers if ticker in prices.columns]
    canonical = prices.loc[:, columns].reindex(calendar)
    buckets = canonical.resample(trading_frequency)
    closes = buckets.last().loc[buckets.size().gt(0)]
    return closes.pct_change(fill_method=None)
