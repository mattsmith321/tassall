"""
tests/market_data/test_custom_source.py

Unit tests for tassall.market_data.sources.custom_source.CustomSource — the
tracked CSV returns loader — plus the BaseSource.frequency_for default hook and
the committed custom_data/SAVINGS.csv artifact.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tassall.market_data.sources.custom_source import CustomSource
from tassall.market_data.sources.yfinance_source import YFinanceSource

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write(dir_path: Path, ticker: str, rows: str) -> None:
    (dir_path / f"{ticker}.csv").write_text("date,return\n" + rows, encoding="utf-8")


def _monthly_rows(returns: list[float], start: str = "2020-01-31") -> str:
    dates = pd.date_range(start, periods=len(returns), freq="ME")
    return "".join(f"{d.date()},{r}\n" for d, r in zip(dates, returns))


class TestFetch:
    def test_adj_close_is_cumprod_of_returns(self, tmp_path):
        _write(tmp_path, "FOO", _monthly_rows([0.01, 0.02, -0.005]))
        df = CustomSource(data_dir=tmp_path).fetch("FOO")

        expected = (1 + pd.Series([0.01, 0.02, -0.005])).cumprod().to_numpy()
        assert np.allclose(df["adj_close"].to_numpy(), expected)
        # First value already includes one period's return (PV/LZP convention).
        assert df["adj_close"].iloc[0] == pytest.approx(1.01)
        assert list(df.columns) == ["ticker", "adj_close"]
        assert (df["ticker"] == "FOO").all()

    def test_zero_returns_produce_flat_index(self, tmp_path):
        _write(tmp_path, "FLAT", _monthly_rows([0.0, 0.0, 0.0]))
        df = CustomSource(data_dir=tmp_path).fetch("FLAT")
        assert np.allclose(df["adj_close"].to_numpy(), 1.0)

    def test_dates_not_snapped_to_month_end(self, tmp_path):
        # source_frequency defaults to "D", so _normalize must NOT snap dates.
        _write(tmp_path, "MID", "2020-01-15,0.01\n2020-02-15,0.01\n")
        df = CustomSource(data_dir=tmp_path).fetch("MID")
        assert df.index[0] == pd.Timestamp("2020-01-15")


class TestValidation:
    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="no data file found for 'NOPE'"):
            CustomSource(data_dir=tmp_path).fetch("NOPE")

    def test_missing_columns_raise(self, tmp_path):
        (tmp_path / "BAD.csv").write_text(
            "date,value\n2020-01-31,0.01\n", encoding="utf-8"
        )
        with pytest.raises(ValueError, match="must have 'date' and 'return'"):
            CustomSource(data_dir=tmp_path).fetch("BAD")

    def test_duplicate_dates_raise(self, tmp_path):
        _write(tmp_path, "DUP", "2020-01-31,0.01\n2020-01-31,0.02\n")
        with pytest.raises(ValueError, match="duplicate dates"):
            CustomSource(data_dir=tmp_path).fetch("DUP")

    @pytest.mark.parametrize("bad", ["nan", "inf", ""])
    def test_non_finite_returns_raise(self, tmp_path, bad):
        _write(tmp_path, "NF", f"2020-01-31,0.01\n2020-02-29,{bad}\n")
        with pytest.raises(ValueError, match="non-finite or missing"):
            CustomSource(data_dir=tmp_path).fetch("NF")

    def test_unparseable_date_raises(self, tmp_path):
        _write(tmp_path, "BD", "not-a-date,0.01\n")
        with pytest.raises(ValueError, match="unparseable date"):
            CustomSource(data_dir=tmp_path).fetch("BD")


class TestFrequencyInference:
    def test_monthly_file_reports_me(self, tmp_path):
        _write(tmp_path, "M", _monthly_rows([0.01] * 6))
        assert CustomSource(data_dir=tmp_path).frequency_for("M") == "ME"

    def test_daily_file_reports_d(self, tmp_path):
        dates = pd.bdate_range("2020-01-01", periods=10)
        rows = "".join(f"{d.date()},0.0001\n" for d in dates)
        _write(tmp_path, "D", rows)
        assert CustomSource(data_dir=tmp_path).frequency_for("D") == "D"

    def test_frequency_for_falls_back_when_missing(self, tmp_path):
        # No file -> default source_frequency ("D"), no exception.
        assert CustomSource(data_dir=tmp_path).frequency_for("GONE") == "D"

    def test_base_frequency_for_default_returns_source_frequency(self):
        # BaseSource default hook: a plain source reports its class frequency.
        assert YFinanceSource().frequency_for("SPY") == "D"


class TestMarketDataDelegation:
    def test_build_source_frequencies_uses_frequency_for(self, tmp_path):
        # CustomSource's class source_frequency defaults to "D"; a monthly file
        # must still surface as "ME" via frequency_for delegation.
        from tassall.contracts import TickerConfig
        from tassall.market_data.market_data import MarketData

        _write(tmp_path, "SAV", _monthly_rows([0.001] * 6))
        source = CustomSource(data_dir=tmp_path)
        market_data = MarketData(fetcher=None, registry={"CUSTOM": source})  # type: ignore[arg-type]

        freqs = market_data._build_source_frequencies(
            [TickerConfig(ticker="SAV", source="CUSTOM")], ["SAV"]
        )
        assert freqs["SAV"] == "ME"


class TestCommittedArtifact:
    def test_cpi_csv_is_baseline_seeded_complete_monthly_deflator(self):
        data_dir = REPO_ROOT / "custom_data"
        source = CustomSource(data_dir=data_dir)
        raw = pd.read_csv(data_dir / "CPI.csv")
        df = source.fetch("CPI")

        assert raw["return"].iloc[0] == 0.0
        assert source.frequency_for("CPI") == "ME"
        assert df["adj_close"].iloc[-1] > df["adj_close"].iloc[0]
        assert (df["adj_close"] > 0).all()

        observed_months = df.index.to_period("M")
        expected_months = pd.period_range(
            observed_months[0],
            observed_months[-1],
            freq="M",
        )
        assert observed_months.equals(expected_months)

    def test_savings_csv_loads_and_is_monthly(self):
        source = CustomSource(data_dir=REPO_ROOT / "custom_data")
        df = source.fetch("SAVINGS")
        assert not df.empty
        assert df["adj_close"].is_monotonic_increasing  # savings never goes down
        assert df.index.min().year <= 1970
        assert source.frequency_for("SAVINGS") == "ME"

    def test_cd_csv_loads_and_is_monotonic(self):
        source = CustomSource(data_dir=REPO_ROOT / "custom_data")
        df = source.fetch("CD")
        assert df["adj_close"].is_monotonic_increasing
        assert df.index.min().year <= 1970
        assert source.frequency_for("CD") == "ME"

    def test_checking_csv_is_flat_zero(self):
        source = CustomSource(data_dir=REPO_ROOT / "custom_data")
        df = source.fetch("CHECKING")
        # Constant 0% -> flat index at 1.0 throughout.
        assert np.allclose(df["adj_close"].to_numpy(), 1.0)
