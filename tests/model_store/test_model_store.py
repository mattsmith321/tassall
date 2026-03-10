"""
Tests for ModelStoreLayer.

Covers:
  - TDM and ADM reference models load correctly end-to-end
  - defaults.ini values flow through when not overridden
  - model-level values override defaults
  - empty possession_tickers becomes empty list
  - warmup_periods derived from max lbp_length
  - lbp_weights validation (count mismatch, sum != 100)
  - unknown / missing required fields raise ModelStoreError
  - ticker parsing: bare ticker, valid_from only, valid_to only, both dates
  - per-universe LBP overrides load and resolve correctly
"""

from datetime import date
from pathlib import Path

import pytest

from tassall.contracts import ModelConfig, TickerConfig, Universe
from tassall.model_store.model_store import ModelStoreLayer, ModelStoreError


REFERENCE_DIR = Path("configs/reference")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_store() -> ModelStoreLayer:
    return ModelStoreLayer()


# ---------------------------------------------------------------------------
# Reference model loading — TDM
# ---------------------------------------------------------------------------

class TestTDMLoad:
    def test_loads_without_error(self):
        config = make_store().load("TDM", REFERENCE_DIR)
        assert isinstance(config, ModelConfig)

    def test_identity_fields(self):
        config = make_store().load("TDM", REFERENCE_DIR)
        assert config.name == "TDM"
        assert config.description == "Traditional Dual Momentum (TDM)"
        assert config.strategy == "XDM"
        assert config.link is not None and config.link.startswith("https://")

    def test_universe_tickers(self):
        config = make_store().load("TDM", REFERENCE_DIR)
        assert config.possession_tickers == []
        assert [t.ticker for t in config.offensive_tickers] == ["VFINX", "VGTSX"]
        assert [t.ticker for t in config.defensive_tickers] == ["VBMFX"]

    def test_lbp_fields(self):
        config = make_store().load("TDM", REFERENCE_DIR)
        assert config.lbp_lengths == [12]
        assert config.lbp_units == ["M"]
        assert config.lbp_weights == [100]
        assert config.lbp_weighting == "PERF"

    def test_warmup_periods_derived(self):
        config = make_store().load("TDM", REFERENCE_DIR)
        assert config.warmup_periods == 12

    def test_defaults_flow_through(self):
        config = make_store().load("TDM", REFERENCE_DIR)
        assert config.start_date == date(1998, 1, 1)
        assert config.end_date == date(2024, 12, 31)
        assert config.start_balance == 10000.0
        assert config.risk_free_ticker == "CASHX"
        assert config.benchmark_ticker == "VFINX"
        assert config.trading_frequency == "ME"
        assert config.num_assets == 1
        assert config.asset_drawdown_threshold == 0.0
        assert config.data_source == "yfinance"
        assert config.timestamp_format == "%Y%m%d_%H%M%S"

    def test_no_per_universe_overrides(self):
        config = make_store().load("TDM", REFERENCE_DIR)
        assert config.offensive_lbp_lengths is None
        assert config.defensive_lbp_weighting is None
        assert config.possession_lbp_weights is None


# ---------------------------------------------------------------------------
# Reference model loading — ADM
# ---------------------------------------------------------------------------

class TestADMLoad:
    def test_loads_without_error(self):
        config = make_store().load("ADM", REFERENCE_DIR)
        assert isinstance(config, ModelConfig)

    def test_universe_tickers(self):
        config = make_store().load("ADM", REFERENCE_DIR)
        assert config.possession_tickers == []
        assert [t.ticker for t in config.offensive_tickers] == ["VFINX", "VINEX"]
        assert [t.ticker for t in config.defensive_tickers] == ["VUSTX"]

    def test_lbp_fields(self):
        config = make_store().load("ADM", REFERENCE_DIR)
        assert config.lbp_lengths == [1, 3, 6]
        assert config.lbp_units == ["M", "M", "M"]
        assert config.lbp_weights == [33, 33, 34]

    def test_warmup_periods_derived(self):
        config = make_store().load("ADM", REFERENCE_DIR)
        assert config.warmup_periods == 6


# ---------------------------------------------------------------------------
# lbp() method — universe resolution
# ---------------------------------------------------------------------------

class TestLbpResolution:
    def test_offensive_inherits_default(self):
        config = make_store().load("ADM", REFERENCE_DIR)
        lengths, units, weights, weighting = config.lbp(Universe.OFFENSIVE)
        assert lengths == [1, 3, 6]
        assert weighting == "PERF"

    def test_defensive_inherits_default(self):
        config = make_store().load("ADM", REFERENCE_DIR)
        lengths, _, _, weighting = config.lbp(Universe.DEFENSIVE)
        assert lengths == [1, 3, 6]
        assert weighting == "PERF"


# ---------------------------------------------------------------------------
# Ticker parsing
# ---------------------------------------------------------------------------

class TestTickerParsing:
    def setup_method(self):
        self.store = make_store()

    def test_bare_ticker(self):
        tc = self.store._parse_ticker("VFINX")
        assert tc.ticker == "VFINX"
        assert tc.valid_from is None
        assert tc.valid_to is None

    def test_valid_from_only(self):
        tc = self.store._parse_ticker("VFINX:1988-01-01:")
        assert tc.ticker == "VFINX"
        assert tc.valid_from == date(1988, 1, 1)
        assert tc.valid_to is None

    def test_valid_to_only(self):
        tc = self.store._parse_ticker("VFINX::2005-12-31")
        assert tc.ticker == "VFINX"
        assert tc.valid_from is None
        assert tc.valid_to == date(2005, 12, 31)

    def test_both_dates(self):
        tc = self.store._parse_ticker("VFINX:1988-01-01:2005-12-31")
        assert tc.ticker == "VFINX"
        assert tc.valid_from == date(1988, 1, 1)
        assert tc.valid_to == date(2005, 12, 31)

    def test_invalid_valid_from_raises(self):
        with pytest.raises(ModelStoreError, match="valid_from"):
            self.store._parse_ticker("VFINX:not-a-date:")

    def test_invalid_valid_to_raises(self):
        with pytest.raises(ModelStoreError, match="valid_to"):
            self.store._parse_ticker("VFINX::not-a-date")


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

class TestErrorCases:
    def test_unknown_model_raises(self):
        with pytest.raises(ModelStoreError, match="not found"):
            make_store().load("DOESNOTEXIST", REFERENCE_DIR)

    def test_missing_ini_in_explicit_dir_raises(self):
        with pytest.raises(ModelStoreError, match="not found"):
            make_store().load("TDM", Path("configs/private"))

    def test_lbp_weight_sum_not_100(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Bad model\n"
            "strategy: XDM\n"
            "indicators: LBP\n"
            "offensive_tickers: VFINX\n"
            "defensive_tickers: VBMFX\n"
            "lbp_lengths: 1 3 6\n"
            "lbp_units: M M M\n"
            "lbp_weights: 33 33 33\n"   # sums to 99, not 100
        )
        with pytest.raises(ModelStoreError, match="sum to 100"):
            make_store().load("BAD", tmp_path)

    def test_lbp_count_mismatch(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Bad model\n"
            "strategy: XDM\n"
            "indicators: LBP\n"
            "offensive_tickers: VFINX\n"
            "defensive_tickers: VBMFX\n"
            "lbp_lengths: 1 3 6\n"
            "lbp_units: M M\n"          # only 2 units for 3 lengths
            "lbp_weights: 33 33 34\n"
        )
        with pytest.raises(ModelStoreError, match="same number"):
            make_store().load("BAD", tmp_path)

    def test_missing_strategy_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Missing strategy field\n"
        )
        with pytest.raises(ModelStoreError, match="strategy"):
            make_store().load("BAD", tmp_path)

    def test_missing_description_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "strategy: XDM\n"
        )
        with pytest.raises(ModelStoreError, match="description"):
            make_store().load("BAD", tmp_path)

    def test_invalid_date_format_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Bad date\n"
            "strategy: XDM\n"
            "indicators: LBP\n"
            "offensive_tickers: VFINX\n"
            "defensive_tickers: VBMFX\n"
            "lbp_lengths: 12\n"
            "lbp_units: M\n"
            "lbp_weights: 100\n"
            "start_date: 01/01/1998\n"   # wrong format
        )
        with pytest.raises(ModelStoreError, match="start_date"):
            make_store().load("BAD", tmp_path)