import numpy as np
import pandas as pd
import pytest

from tassall.indicators.period_return import compute_period_return


@pytest.mark.parametrize(
    ("freq", "dates", "values", "expected"),
    [
        (
            "ME",
            ["01-15", "01-31", "02-15", "02-29"],
            [100, 100, 80, 80],
            [np.nan, -0.2],
        ),
        (
            "ME",
            ["01-31", "02-29", "03-31", "04-30"],
            [100, 110, 88, 95],
            [np.nan, 0.1, -0.2, 95 / 88 - 1],
        ),
        (
            "W-FRI",
            ["01-05", "01-12", "01-22", "01-26"],
            [100, 80, 95, 100],
            [np.nan, -0.2, 0.25],
        ),
        (
            "B",
            ["06-27", "06-28", "06-30", "07-01"],
            [100, 100, 75, 75],
            [np.nan, 0, -0.25],
        ),
        ("D", ["05-23", "05-24", "05-28"], [100, 110, 88], [np.nan, 0.1, -0.2]),
        ("ME", ["01-31", "02-29", "03-05"], [np.nan, 100, 80], [np.nan, np.nan, -0.2]),
        (
            "W-FRI",
            ["01-05", "01-12", "01-17"],
            [100, np.nan, 80],
            [np.nan, np.nan, np.nan],
        ),
        (
            "ME",
            ["01-31", "02-29", "03-05"],
            [100, np.nan, 80],
            [np.nan, np.nan, np.nan],
        ),
    ],
)
def test_period_closes(freq, dates, values, expected):
    calendar = pd.to_datetime(["2024-" + day for day in dates])
    prices = pd.DataFrame({"A": values}, index=calendar)
    result = compute_period_return(prices, ["A"], freq, calendar)
    assert np.allclose(result["A"], expected, equal_nan=True)


@pytest.mark.parametrize(
    "freq", ["D", "B", "ME", "W-MON", "W-TUE", "W-WED", "W-THU", "W-FRI"]
)
def test_later_prices_never_change_a_completed_return(freq):
    calendar = pd.date_range("2024-05-01", "2024-07-10")
    prices = pd.DataFrame({"A": 100 + np.arange(len(calendar))}, index=calendar)
    full = compute_period_return(prices, ["A"], freq, calendar)
    for end in calendar[-15:]:
        truncated = compute_period_return(
            prices.loc[:end], ["A"], freq, calendar[calendar <= end]
        )
        pd.testing.assert_frame_equal(truncated.loc[:end], full.loc[:end])
