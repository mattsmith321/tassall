"""
tests/test_orchestrator.py

Unit tests for tassall.orchestrator.Orchestrator.

Specifically covers frequency compatibility validation —
the cross-layer check that runs post-fetch before indicators.

All market data I/O is mocked. These tests do not touch disk or network.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from tassall.contracts import LbpConfig, Model, PriceData, TaaConfig, TickerConfig
from tassall.orchestrator import Orchestrator, FrequencyCompatibilityError
from tests.conftest import make_daily_prices


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_price_data(source_frequencies: dict[str, str]) -> PriceData:
    """Build a minimal PriceData with controlled source_frequencies."""
    tickers = list(source_frequencies.keys())
    n = 24
    idx = pd.date_range("2022-01-31", periods=n, freq="ME")
    prices = pd.DataFrame(
        {t: [100.0 + i for i in range(n)] for t in tickers},
        index=idx,
    )
    return PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=prices.notna(),
        date_range=(date(2022, 1, 31), date(2023, 12, 31)),
        tickers=tickers,
        source_frequencies=source_frequencies,
    )


def make_model(
    trading_frequency: str = "ME",
    lbp_units: list[str] | None = None,
) -> Model:
    units = lbp_units or ["M"]
    return Model(
        name="compat_test",
        description="",
        strategy="XDM",
        trading_frequency=trading_frequency,
        taa_config=TaaConfig(default_lbp=LbpConfig(lengths=[12], units=units, weights=[100])),
        offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
        defensive_tickers=[TickerConfig(ticker="CASH", source="PV")],
        risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
    )


# ---------------------------------------------------------------------------
# All-daily sources: no restrictions apply
# ---------------------------------------------------------------------------

class TestAllDailyCompatibility:

    def test_daily_sources_monthly_trading_passes(self):
        """All-daily sources with monthly trading — valid."""
        prices = make_price_data({"SPY": "D", "IEF": "D", "BIL": "D"})
        model = make_model(trading_frequency="ME")
        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_daily_sources_weekly_trading_passes(self):
        """All-daily sources with weekly trading — valid."""
        prices = make_price_data({"SPY": "D", "IEF": "D"})
        model = make_model(trading_frequency="W-FRI")
        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_daily_sources_daily_lbp_unit_passes(self):
        """All-daily sources with a daily lookback unit — valid."""
        prices = make_price_data({"SPY": "D", "IEF": "D"})
        model = make_model(trading_frequency="ME", lbp_units=["D"])
        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_empty_source_frequencies_passes(self):
        """No tickers at all — trivially compatible."""
        prices = make_price_data({})
        model = make_model()
        Orchestrator.validate_frequency_compatibility(prices, model)


# ---------------------------------------------------------------------------
# Monthly source present: restricted mode
# ---------------------------------------------------------------------------

class TestMonthlySourceRestrictions:

    def test_monthly_source_monthly_trading_passes(self):
        """Monthly source with monthly trading frequency and monthly LBP — valid."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["M"])
        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_weekly_trading_raises(self):
        """Monthly source with weekly trading frequency — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="W-FRI")
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_daily_trading_raises(self):
        """Monthly source with daily trading frequency — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="D")
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_business_daily_trading_raises(self):
        """Monthly source with business-daily trading frequency — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="B")
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_daily_lbp_unit_raises(self):
        """Monthly source with a daily LBP lookback unit — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["D"])
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_weekly_lbp_unit_raises(self):
        """Monthly source with a weekly LBP lookback unit — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["W"])
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_error_names_offending_tickers(self):
        """The error message must identify which tickers are monthly-sourced."""
        prices = make_price_data({"SPY": "D", "CASH": "ME", "TBILLS": "ME"})
        model = make_model(trading_frequency="W-FRI")
        with pytest.raises(FrequencyCompatibilityError) as exc_info:
            Orchestrator.validate_frequency_compatibility(prices, model)
        msg = str(exc_info.value)
        assert "CASH" in msg
        assert "TBILLS" in msg

    def test_error_names_offending_trading_frequency(self):
        """The error message must identify the incompatible trading frequency."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="W-FRI")
        with pytest.raises(FrequencyCompatibilityError) as exc_info:
            Orchestrator.validate_frequency_compatibility(prices, model)
        assert "W-FRI" in str(exc_info.value)

    def test_error_names_offending_lbp_units(self):
        """The error message must identify the incompatible LBP unit(s)."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["D"])
        with pytest.raises(FrequencyCompatibilityError) as exc_info:
            Orchestrator.validate_frequency_compatibility(prices, model)
        assert "D" in str(exc_info.value)

    def test_all_monthly_sources_pass_with_monthly_config(self):
        """All tickers monthly-sourced with a monthly model — should pass."""
        prices = make_price_data({"SPY": "ME", "CASH": "ME", "BONDS": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["M"])
        Orchestrator.validate_frequency_compatibility(prices, model)


# ---------------------------------------------------------------------------
# validate_frequency_compatibility is called by Orchestrator.run()
# ---------------------------------------------------------------------------

class TestOrchestratorCallsValidation:

    def test_validation_called_after_fetch(self):
        """
        Orchestrator.run() must call validate_frequency_compatibility
        after market_data.fetch() and before any downstream layer.
        """
        with patch.object(Orchestrator, "validate_frequency_compatibility") as mock_validate, \
             patch("tassall.orchestrator.MarketData") as mock_md_class, \
             patch("tassall.orchestrator.ModelStore") as mock_store_class, \
             patch("tassall.orchestrator.build_registry", return_value={}), \
             patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()):

            mock_store = mock_store_class.return_value
            mock_model = make_model()
            mock_store.load.return_value = mock_model

            mock_md = mock_md_class.return_value
            mock_prices = make_price_data({"SPY": "D"})
            mock_md.fetch.return_value = mock_prices

            orch = Orchestrator()
            orch.run(["TEST"])

            mock_validate.assert_called_once_with(mock_prices, mock_model)

    def test_validation_error_isolates_model(self):
        """
        A FrequencyCompatibilityError must be caught per-model and must not
        abort the batch run. The second model must still be attempted.
        """
        with patch.object(
                Orchestrator,
                "validate_frequency_compatibility",
                side_effect=FrequencyCompatibilityError("test error")
             ), \
             patch("tassall.orchestrator.MarketData") as mock_md_class, \
             patch("tassall.orchestrator.ModelStore") as mock_store_class, \
             patch("tassall.orchestrator.build_registry", return_value={}), \
             patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()):

            mock_store = mock_store_class.return_value
            mock_store.load.side_effect = [make_model(), make_model()]

            mock_md = mock_md_class.return_value
            mock_md.fetch.return_value = make_price_data({"SPY": "D"})

            orch = Orchestrator()
            orch.run(["MODEL_A", "MODEL_B"])

            # Both models must have been attempted despite the first failing validation
            assert mock_store.load.call_count == 2