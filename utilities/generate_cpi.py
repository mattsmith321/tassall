"""Generate the committed monthly CPI return series from FRED CPIAUCNS."""

from __future__ import annotations

import os
from pathlib import Path

from fredapi import Fred

SERIES_ID = "CPIAUCNS"
REPO_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = REPO_ROOT / "custom_data" / "CPI.csv"


def main() -> None:
    """Fetch CPIAUCNS, convert levels to monthly returns, and write CPI.csv."""
    fred = Fred(api_key=os.environ["FRED_API_KEY"])
    # CPIAUCNS can omit an observation month (October 2025 was not collected).
    # Carry the last level through such a month so the committed artifact keeps
    # the gap-free monthly invariant required by observation_bounds.
    cpi = fred.get_series(SERIES_ID).resample("ME").last().ffill().dropna()
    monthly_return = cpi.pct_change()
    monthly_return.iloc[0] = 0.0
    monthly_return.round(8).rename("return").rename_axis("date").to_csv(OUTPUT_PATH)
    print(f"Wrote {len(monthly_return)} monthly rows to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
