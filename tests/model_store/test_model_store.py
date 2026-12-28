"""
Tests for ModelStore.

Covers:
  - configs/test fixture models (TDM/ADM/SPY/PORTFOLIO/BAA) load correctly
  - defaults.ini cascade: section > file-local [DEFAULT] > global defaults
  - warmup_days derived unit-aware across all universe LBP configs
  - LBP parsing: unit/weight defaults, validation (count mismatch, sum != 100)
  - per-universe LBP overrides: hydration, lbp(universe) resolution, and the
    incomplete-overrides error
  - hydration validation: required fields, unknown strategy, ASSET tickers,
    TAA 'indicators: LBP' requirement, portfolio weights
  - ticker token parsing: source prefix, date bounds, backfill chains,
    registry consultation and recursion guard
  - resolution grammar: bare NAME / file.ini / file.ini:SECTION, resolve_all,
    case-insensitivity, error paths
"""

import configparser
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tassall.contracts import LbpConfig, Model, TickerConfig, Universe
from tassall.model_store.model_store import ModelError, ModelStore

CONFIGS_DIR = Path("configs")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_model_store() -> ModelStore:
    return ModelStore()


def _write_status_model(tmp_path: Path, extra: str = "") -> Path:
    """Write a minimal UTF-8-without-BOM ASSET model for status tests."""
    ini = tmp_path / "status.ini"
    ini.write_text(
        "[STATUS-TEST]\n"
        "description: Status parsing test\n"
        "strategy: ASSET\n"
        "tickers: SPY\n"
        f"{extra}",
        encoding="utf-8",
    )
    return ini


class TestModelStatus:
    def test_omitted_status_defaults_empty(self, tmp_path):
        _write_status_model(tmp_path)
        model = make_model_store().load("STATUS-TEST", tmp_path)
        assert model.status == ""
        assert model.notes == ""
        assert model.verify == ""

    def test_verify_metadata_is_trimmed_but_not_parsed(self, tmp_path):
        _write_status_model(tmp_path, "verify:   malformed baseline   \n")

        model = make_model_store().load("STATUS-TEST", tmp_path)

        assert model.verify == "malformed baseline"

    @pytest.mark.parametrize("status", ["excluded", "benchmark"])
    def test_allowed_status_parsed(self, tmp_path, status):
        _write_status_model(tmp_path, f"status: {status}\n")
        model = make_model_store().load("STATUS-TEST", tmp_path)
        assert model.status == status

    def test_status_normalized_to_lowercase(self, tmp_path):
        _write_status_model(tmp_path, "status: BENCHMARK\n")
        model = make_model_store().load("STATUS-TEST", tmp_path)
        assert model.status == "benchmark"

    def test_invalid_status_names_valid_values(self, tmp_path):
        _write_status_model(tmp_path, "status: bogus\n")
        with pytest.raises(ModelError) as exc_info:
            make_model_store().load("STATUS-TEST", tmp_path)
        message = str(exc_info.value)
        assert "status" in message
        assert "benchmark" in message
        assert "excluded" in message

    def test_multiline_notes_carried_from_configparser(self, tmp_path):
        _write_status_model(
            tmp_path,
            "status: excluded\nnotes: First line\n    second line\n    third line\n",
        )
        model = make_model_store().load("STATUS-TEST", tmp_path)
        assert model.notes == "First line\nsecond line\nthird line"


# ---------------------------------------------------------------------------
# Test config loading — TDM-TEST
# ---------------------------------------------------------------------------


class TestTDMTestLoad:
    """Verifies that the TDM-TEST fixture config loads and has expected fields."""

    def test_loads_without_error(self):
        from tests.fixtures import TDM_TEST

        assert isinstance(TDM_TEST, Model)

    def test_identity_fields(self):
        from tests.fixtures import TDM_TEST

        assert TDM_TEST.key == "TDM-Test"
        assert TDM_TEST.strategy == "XDM"

    def test_universe_tickers(self):
        from tests.fixtures import TDM_TEST

        assert [t.ticker for t in TDM_TEST.offensive_tickers] == ["VFINX", "VGTSX"]
        assert [t.ticker for t in TDM_TEST.defensive_tickers] == ["VBMFX"]
        assert TDM_TEST.possession_tickers == []

    def test_pv_sources(self):
        from tests.fixtures import TDM_TEST

        # source = PV at model level flows through to all TickerConfig.source fields
        assert all(t.source == "PV" for t in TDM_TEST.offensive_tickers)
        assert all(t.source == "PV" for t in TDM_TEST.defensive_tickers)
        # The INI default RISKFREE resolves through TDM-Test's PV model source.
        assert TDM_TEST.risk_free_ticker.source == "PV"
        assert TDM_TEST.risk_free_ticker.ticker == "CASHX"
        assert TDM_TEST.benchmark_ticker.source == "PV"
        assert TDM_TEST.inflation_ticker == TickerConfig(
            ticker="CPIAUCSL",
            source="FRED",
            backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"),
        )

    def test_lbp_fields(self):
        from tests.fixtures import TDM_TEST

        cfg = TDM_TEST.taa_config.default_lbp
        assert cfg.lengths == [12]
        assert cfg.units == ["M"]
        assert cfg.weights == [100]
        assert cfg.weighting == "PERF"

    def test_date_window(self):
        from datetime import date

        from tests.fixtures import TDM_TEST

        assert TDM_TEST.start_date == date(2003, 1, 1)
        assert TDM_TEST.end_date == date(2022, 12, 31)

    def test_warmup_days_derived(self):
        from tests.fixtures import TDM_TEST

        assert TDM_TEST.warmup_days == 403


# ---------------------------------------------------------------------------
# Test config loading - SPY-TEST
# ---------------------------------------------------------------------------


class TestSPYTestLoad:
    """Verifies that the SPY-Test fixture config loads and has expected fields."""

    def test_loads_without_error(self):
        from tests.fixtures import SPY_TEST

        assert isinstance(SPY_TEST, Model)

    def test_identity_fields(self):
        from tests.fixtures import SPY_TEST

        assert SPY_TEST.key == "SPY-Test"
        assert SPY_TEST.strategy == "ASSET"

    def test_offensive_ticker(self):
        from tests.fixtures import SPY_TEST

        assert SPY_TEST.tickers[0].ticker == "SPY"

    def test_warmup_days_zero(self):
        from tests.fixtures import SPY_TEST

        assert SPY_TEST.warmup_days == 0

    def test_pv_source(self):
        from tests.fixtures import SPY_TEST

        assert SPY_TEST.risk_free_ticker.source == "PV"
        assert SPY_TEST.tickers[0].source == "PV"


# ---------------------------------------------------------------------------
# Test config loading — ADM-TEST
# ---------------------------------------------------------------------------


class TestADMTestLoad:
    """Verifies that the ADM-TEST fixture config loads and has expected fields."""

    def test_loads_without_error(self):
        from tests.fixtures import ADM_TEST

        assert isinstance(ADM_TEST, Model)

    def test_universe_tickers(self):
        from tests.fixtures import ADM_TEST

        assert ADM_TEST.possession_tickers == []
        assert [t.ticker for t in ADM_TEST.offensive_tickers] == ["VFINX", "VINEX"]
        assert [t.ticker for t in ADM_TEST.defensive_tickers] == ["VUSTX"]

    def test_lbp_fields(self):
        from tests.fixtures import ADM_TEST

        cfg = ADM_TEST.taa_config.default_lbp
        assert cfg.lengths == [1, 3, 6]
        assert cfg.units == ["M", "M", "M"]
        assert cfg.weights == [33, 33, 34]

    def test_warmup_days_derived(self):
        from tests.fixtures import ADM_TEST

        assert ADM_TEST.warmup_days == 217


# ---------------------------------------------------------------------------
# lbp() method — universe resolution
# ---------------------------------------------------------------------------


class TestLbpResolution:
    def test_offensive_inherits_default(self):
        from tests.fixtures import ADM_TEST

        cfg = ADM_TEST.taa_config.lbp(Universe.OFFENSIVE)
        assert cfg.lengths == [1, 3, 6]
        assert cfg.weighting == "PERF"

    def test_defensive_inherits_default(self):
        from tests.fixtures import ADM_TEST

        cfg = ADM_TEST.taa_config.lbp(Universe.DEFENSIVE)
        assert cfg.lengths == [1, 3, 6]
        assert cfg.weighting == "PERF"


# ---------------------------------------------------------------------------
# Ticker parsing
# ---------------------------------------------------------------------------


class TestTickerParsing:
    def setup_method(self):
        self.store = make_model_store()

    def test_bare_ticker(self):
        tc = self.store._parse_ticker("VFINX", "YF")
        assert tc.ticker == "VFINX"
        assert tc.source == "YF"
        assert tc.valid_from is None
        assert tc.valid_to is None

    def test_valid_from_only(self):
        tc = self.store._parse_ticker("VFINX:1988-01-01:", "YF")
        assert tc.ticker == "VFINX"
        assert tc.valid_from == date(1988, 1, 1)
        assert tc.valid_to is None

    def test_valid_to_only(self):
        tc = self.store._parse_ticker("VFINX::2005-12-31", "YF")
        assert tc.ticker == "VFINX"
        assert tc.valid_from is None
        assert tc.valid_to == date(2005, 12, 31)

    def test_both_dates(self):
        tc = self.store._parse_ticker("VFINX:1988-01-01:2005-12-31", "YF")
        assert tc.ticker == "VFINX"
        assert tc.valid_from == date(1988, 1, 1)
        assert tc.valid_to == date(2005, 12, 31)

    def test_source_prefix_extracted(self):
        tc = self.store._parse_ticker("PV|CASHX", "YF")
        assert tc.source == "PV"
        assert tc.ticker == "CASHX"
        assert tc.valid_from is None
        assert tc.valid_to is None

    def test_source_prefix_with_valid_from(self):
        tc = self.store._parse_ticker("YF|SPY:1994-01-01:", "PV")
        assert tc.source == "YF"
        assert tc.ticker == "SPY"
        assert tc.valid_from == date(1994, 1, 1)
        assert tc.valid_to is None

    def test_source_prefix_with_both_dates(self):
        tc = self.store._parse_ticker("YF|TSLA:2012-01-01:2023-12-31", "PV")
        assert tc.source == "YF"
        assert tc.ticker == "TSLA"
        assert tc.valid_from == date(2012, 1, 1)
        assert tc.valid_to == date(2023, 12, 31)

    def test_source_prefix_overrides_default(self):
        tc = self.store._parse_ticker("FRED|DTB3", "YF")
        assert tc.source == "FRED"
        assert tc.ticker == "DTB3"

    def test_csv_savings_token(self):
        # The [SAVINGS] model's ticker: CSV|SAVINGS
        tc = self.store._parse_ticker("CSV|SAVINGS", "YF")
        assert tc.source == "CSV"
        assert tc.ticker == "SAVINGS"
        assert tc.backfill is None

    def test_no_prefix_uses_default_source(self):
        tc = self.store._parse_ticker("VFINX", "YF")
        assert tc.source == "YF"

    def test_no_prefix_uses_pv_default(self):
        tc = self.store._parse_ticker("CASH", "PV")
        assert tc.source == "PV"
        assert tc.ticker == "CASH"

    def test_invalid_valid_from_raises(self):
        with pytest.raises(ModelError, match="valid_from"):
            self.store._parse_ticker("VFINX:not-a-date:", "YF")

    def test_invalid_valid_to_raises(self):
        with pytest.raises(ModelError, match="valid_to"):
            self.store._parse_ticker("VFINX::not-a-date", "YF")


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------


class TestErrorCases:
    def test_unknown_model_raises(self):
        with pytest.raises(ModelError, match="not found"):
            make_model_store().load("doesnotexist", CONFIGS_DIR)

    def test_missing_model_in_explicit_dir_raises(self, tmp_path):
        """An explicit config_dir that doesn't contain the model raises —
        uses tmp_path so the result never depends on machine-local configs."""
        with pytest.raises(ModelError, match="not found"):
            make_model_store().load("TDM", tmp_path)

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
            "lbp_weights: 33 33 33\n"  # sums to 99, not 100
        )
        with pytest.raises(ModelError, match="sum to 100"):
            make_model_store().load("BAD", tmp_path)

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
            "lbp_units: M M\n"  # only 2 units for 3 lengths
            "lbp_weights: 33 33 34\n"
        )
        with pytest.raises(ModelError, match="same number"):
            make_model_store().load("BAD", tmp_path)

    def test_missing_strategy_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text("[BAD]\ndescription: Missing strategy field\n")
        with pytest.raises(ModelError, match="strategy"):
            make_model_store().load("BAD", tmp_path)

    def test_missing_description_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text("[BAD]\nstrategy: XDM\n")
        with pytest.raises(ModelError, match="description"):
            make_model_store().load("BAD", tmp_path)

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
            "start_date: 01/01/1998\n"  # wrong format
        )
        with pytest.raises(ModelError, match="start_date"):
            make_model_store().load("BAD", tmp_path)

    def test_portfolio_missing_weights_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Missing portfolio weights\n"
            "strategy: PORTFOLIO\n"
            "tickers: VTSMX VGTSX VBMFX\n"
            # portfolio_weights absent
        )
        with pytest.raises(ModelError, match="portfolio_weights"):
            make_model_store().load("BAD", tmp_path)

    def test_portfolio_weight_count_mismatch_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Weight count mismatch\n"
            "strategy: PORTFOLIO\n"
            "tickers: VTSMX VGTSX VBMFX\n"
            "portfolio_weights: 50 50\n"
        )
        with pytest.raises(ModelError, match="counts must match"):
            make_model_store().load("BAD", tmp_path)

    def test_portfolio_weight_sum_not_100_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Weights don't sum to 100\n"
            "strategy: PORTFOLIO\n"
            "tickers: VTSMX VGTSX VBMFX\n"
            "portfolio_weights: 50 30 19\n"
        )
        with pytest.raises(ModelError, match="sum to 100"):
            make_model_store().load("BAD", tmp_path)

    def test_invalid_possession_mode_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Bad possession mode\n"
            "strategy: XDM\n"
            "indicators: LBP\n"
            "offensive_tickers: SPY EFA\n"
            "defensive_tickers: IEF\n"
            "possession_tickers: VWO BND\n"
            "possession_mode: CANARY\n"
            "lbp_lengths: 12\n"
            "lbp_units: M\n"
            "lbp_weights: 100\n"
        )
        with pytest.raises(ModelError, match="possession_mode"):
            make_model_store().load("BAD", tmp_path)

    def test_possession_breadth_threshold_zero_raises(self, tmp_path):
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Bad threshold\n"
            "strategy: XDM\n"
            "indicators: LBP\n"
            "offensive_tickers: SPY EFA\n"
            "defensive_tickers: IEF\n"
            "possession_tickers: VWO BND\n"
            "possession_mode: BREADTH\n"
            "possession_breadth_threshold: 0\n"
            "lbp_lengths: 12\n"
            "lbp_units: M\n"
            "lbp_weights: 100\n"
        )
        with pytest.raises(ModelError, match="possession_breadth_threshold"):
            make_model_store().load("BAD", tmp_path)

    def test_invalid_mode_wins_over_non_integer_threshold(self, tmp_path):
        # Both fields invalid: the mode ModelError must surface first, not the
        # bare int() ValueError from the threshold conversion.
        ini = tmp_path / "bad.ini"
        ini.write_text(
            "[BAD]\n"
            "description: Both possession fields invalid\n"
            "strategy: XDM\n"
            "indicators: LBP\n"
            "offensive_tickers: SPY EFA\n"
            "defensive_tickers: IEF\n"
            "possession_tickers: VWO BND\n"
            "possession_mode: CANARY\n"
            "possession_breadth_threshold: abc\n"
            "lbp_lengths: 12\n"
            "lbp_units: M\n"
            "lbp_weights: 100\n"
        )
        with pytest.raises(ModelError, match="possession_mode"):
            make_model_store().load("BAD", tmp_path)


# ---------------------------------------------------------------------------
# Portfolio test fixture
# ---------------------------------------------------------------------------


class TestPortfolioTestLoad:
    """Verifies that the PORTFOLIO-TEST fixture config loads and has expected fields."""

    def test_loads_without_error(self):
        from tests.fixtures import PORTFOLIO_TEST

        assert isinstance(PORTFOLIO_TEST, Model)

    def test_identity_fields(self):
        from tests.fixtures import PORTFOLIO_TEST

        assert PORTFOLIO_TEST.key == "BH-Three-Funds-Test"
        assert PORTFOLIO_TEST.strategy == "PORTFOLIO"

    def test_portfolio_weights(self):
        from tests.fixtures import PORTFOLIO_TEST

        assert PORTFOLIO_TEST.portfolio_config.weights == [50, 30, 20]

    def test_weights_count_matches_tickers(self):
        from tests.fixtures import PORTFOLIO_TEST

        assert len(PORTFOLIO_TEST.portfolio_config.weights) == len(
            PORTFOLIO_TEST.tickers
        )

    def test_weights_sum_to_100(self):
        from tests.fixtures import PORTFOLIO_TEST

        assert sum(PORTFOLIO_TEST.portfolio_config.weights) == 100

    def test_rebalance_frequency(self):
        from tests.fixtures import PORTFOLIO_TEST

        assert PORTFOLIO_TEST.portfolio_config.rebalance_frequency == "YE"


# ---------------------------------------------------------------------------
# BAA test fixture
# ---------------------------------------------------------------------------


class TestBAATestLoad:
    """Verifies that the BAA-TEST fixture config loads and has expected fields."""

    def test_loads_without_error(self):
        from tests.fixtures import BAA_TEST

        assert isinstance(BAA_TEST, Model)

    def test_identity_fields(self):
        from tests.fixtures import BAA_TEST

        assert BAA_TEST.key == "BAA-Aggressive-Test"
        assert BAA_TEST.strategy == "BAA"

    def test_possession_mode(self):
        from tests.fixtures import BAA_TEST

        assert BAA_TEST.taa_config.possession_mode == "BREADTH"
        assert BAA_TEST.taa_config.possession_breadth_threshold == 1

    def test_13612w_scoring(self):
        from tests.fixtures import BAA_TEST

        cfg = BAA_TEST.taa_config.default_lbp
        assert cfg.lengths == [1, 3, 6, 12]
        assert cfg.weights == [63, 21, 11, 5]

    def test_canary_tickers(self):
        from tests.fixtures import BAA_TEST

        tickers = [t.ticker for t in BAA_TEST.possession_tickers]
        assert tickers == ["VWO", "BND"]

    def test_warmup_days(self):
        from tests.fixtures import BAA_TEST

        assert BAA_TEST.warmup_days == 403


# ---------------------------------------------------------------------------
# Backfill chain parsing
# ---------------------------------------------------------------------------


class TestParseTickerBackfill:
    def setup_method(self):
        self.store = ModelStore()

    def test_inline_chain_two_hops(self):
        tc = self.store._parse_ticker("SPY>VFINX", "YF")
        assert tc.ticker == "SPY"
        assert tc.backfill.ticker == "VFINX"
        assert tc.backfill.backfill is None

    def test_inline_chain_three_hops(self):
        tc = self.store._parse_ticker("SPY>VFINX>LZP|SPY", "YF")
        assert tc.ticker == "SPY"
        assert tc.backfill.ticker == "VFINX"
        assert tc.backfill.backfill.ticker == "SPY"
        assert tc.backfill.backfill.source == "LZP"

    def test_inline_empty_tail_suppresses_backfill(self):
        tc = self.store._parse_ticker("SPY>", "YF")
        assert tc.ticker == "SPY"
        assert tc.backfill is None

    def test_inline_chain_with_date_bounds(self):
        tc = self.store._parse_ticker("SPY:1993-01-01>VFINX:1988-01-01", "YF")
        assert tc.ticker == "SPY"
        assert tc.valid_from == date(1993, 1, 1)
        assert tc.backfill.ticker == "VFINX"
        assert tc.backfill.valid_from == date(1988, 1, 1)

    def test_inline_chain_with_source_prefix(self):
        tc = self.store._parse_ticker("YF|SPY>PV|VFINX", "YF")
        assert tc.source == "YF"
        assert tc.ticker == "SPY"
        assert tc.backfill.source == "PV"
        assert tc.backfill.ticker == "VFINX"

    def test_registry_applied_when_no_inline_chain(self):
        self.store._backfill_registry.lookup = MagicMock(
            side_effect=lambda t: "VFINX" if t.upper() == "SPY" else None
        )
        tc = self.store._parse_ticker("SPY", "YF")
        assert tc.ticker == "SPY"
        assert tc.backfill.ticker == "VFINX"

    def test_registry_bypassed_when_inline_chain_present(self):
        # Registry would return "SOMETHING_ELSE" for SPY, but inline > takes priority.
        self.store._backfill_registry.lookup = MagicMock(
            side_effect=lambda t: "SOMETHING_ELSE" if t.upper() == "SPY" else None
        )
        tc = self.store._parse_ticker("SPY>VFINX", "YF")
        assert tc.backfill.ticker == "VFINX"

    def test_registry_bypassed_when_empty_tail(self):
        self.store._backfill_registry.lookup = MagicMock(return_value="VFINX")
        tc = self.store._parse_ticker("SPY>", "YF")
        assert tc.backfill is None

    def test_no_backfill_when_not_in_registry(self):
        tc = self.store._parse_ticker("UNKNOWNXYZ", "YF")
        assert tc.backfill is None

    def test_default_source_propagates_to_backfill(self):
        tc = self.store._parse_ticker("SPY>VFINX", "YF")
        assert tc.source == "YF"
        assert tc.backfill.source == "YF"


# ---------------------------------------------------------------------------
# Multi-section resolution — bare name / filename / file:section grammar
# ---------------------------------------------------------------------------


def _write_ini(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


_REQUIRED_DEFAULT_VALUES = (
    ("source", "Tiingo"),
    ("trading_frequency", "ME"),
    ("num_assets", "1"),
    ("start_date", "2020-01-01"),
    ("end_date", "2020-12-31"),
    ("start_balance", "1000"),
    ("risk_free_ticker", "RISKFREE"),
    ("benchmark_ticker", "SPY"),
    ("inflation_ticker", "FRED|CPIAUCSL>FRED|CPIAUCNS"),
)


def _required_defaults_ini(
    omitted_key: str | None = None,
    *,
    source: str | None = None,
    end_date: str | None = None,
) -> str:
    lines = ["[DEFAULT]"]
    for key, value in _REQUIRED_DEFAULT_VALUES:
        if key == omitted_key:
            continue
        if key == "source" and source is not None:
            value = source
        if key == "end_date" and end_date is not None:
            value = end_date
        lines.append(f"{key}: {value}")
    return "\n".join(lines) + "\n"


def _write_minimal_asset_model(
    path: Path,
    *,
    file_defaults: str = "",
    fields: str = "",
) -> Path:
    defaults_section = f"[DEFAULT]\n{file_defaults}" if file_defaults else ""
    return _write_ini(
        path,
        f"{defaults_section}[MODEL]\n"
        "strategy: ASSET\n"
        "description: model\n"
        "ticker: SPY\n"
        f"{fields}",
    )


class TestTradeExecutionHydration:
    def test_default_is_signal_close(self, tmp_path: Path) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(tmp_path / "model.ini")

        model = ModelStore(config_dir=tmp_path).load("MODEL")

        assert model.trade_execution == "signal_close"

    def test_ini_value_is_hydrated(self, tmp_path: Path) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(
            tmp_path / "model.ini", fields="trade_execution: next_close\n"
        )

        model = ModelStore(config_dir=tmp_path).load("MODEL")

        assert model.trade_execution == "next_close"

    def test_illegal_ini_value_is_rejected(self, tmp_path: Path) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(
            tmp_path / "model.ini", fields="trade_execution: someday\n"
        )

        with pytest.raises(ModelError, match="trade_execution"):
            ModelStore(config_dir=tmp_path).load("MODEL")

    def test_portfolio_next_close_ini_value_is_rejected(self, tmp_path: Path) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_ini(
            tmp_path / "portfolio.ini",
            "[PORTFOLIO]\n"
            "strategy: PORTFOLIO\n"
            "description: portfolio\n"
            "tickers: SPY\n"
            "portfolio_weights: 100\n"
            "trade_execution: next_close\n",
        )

        with pytest.raises(ModelError, match="PORTFOLIO"):
            ModelStore(config_dir=tmp_path).load("PORTFOLIO")


class TestAssetCardinalityHydration:
    def _load(self, tmp_path: Path, fields: str = "") -> Model:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(tmp_path / "model.ini", fields=fields)
        return ModelStore(config_dir=tmp_path).load("MODEL")

    def test_absent_defensive_cardinality_defaults_to_one(self, tmp_path: Path) -> None:
        assert self._load(tmp_path).num_defensive_assets == 1

    def test_blank_defensive_cardinality_defaults_to_one(self, tmp_path: Path) -> None:
        assert (
            self._load(tmp_path, "num_defensive_assets:   \n").num_defensive_assets == 1
        )

    def test_defensive_cardinality_is_parsed(self, tmp_path: Path) -> None:
        assert (
            self._load(tmp_path, "num_defensive_assets: 3\n").num_defensive_assets == 3
        )

    @pytest.mark.parametrize(
        ("field_name", "value"),
        [
            ("num_assets", 0),
            ("num_assets", -2),
            ("num_defensive_assets", 0),
            ("num_defensive_assets", -2),
        ],
    )
    def test_non_positive_cardinality_is_rejected(
        self,
        tmp_path: Path,
        field_name: str,
        value: int,
    ) -> None:
        with pytest.raises(ModelError) as exc_info:
            self._load(tmp_path, f"{field_name}: {value}\n")

        message = str(exc_info.value)
        assert "MODEL" in message
        assert field_name in message
        assert str(value) in message

    def test_non_integer_defensive_cardinality_is_rejected(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ModelError) as exc_info:
            self._load(tmp_path, "num_defensive_assets: many\n")

        message = str(exc_info.value)
        assert "MODEL" in message
        assert "num_defensive_assets" in message
        assert "many" in message


class TestEndDateDefault:
    _TODAY = date(2026, 8, 4)

    def test_missing_end_date_across_chain_defaults_to_injected_today(
        self, tmp_path: Path
    ) -> None:
        _write_ini(
            tmp_path / "defaults.ini",
            _required_defaults_ini(omitted_key="end_date"),
        )
        _write_minimal_asset_model(tmp_path / "model.ini")

        model = ModelStore(config_dir=tmp_path, today=self._TODAY).load("MODEL")

        assert model.end_date == self._TODAY
        assert model.open_run is True

    def test_file_default_blank_end_date_defaults_to_injected_today(
        self, tmp_path: Path
    ) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(
            tmp_path / "model.ini",
            file_defaults="end_date =\n",
        )

        model = ModelStore(config_dir=tmp_path, today=self._TODAY).load("MODEL")

        assert model.end_date == self._TODAY
        assert model.open_run is True

    def test_section_blank_end_date_shadows_inherited_default(
        self, tmp_path: Path
    ) -> None:
        _write_ini(
            tmp_path / "defaults.ini",
            _required_defaults_ini(end_date="2026-07-31"),
        )
        _write_minimal_asset_model(
            tmp_path / "model.ini",
            fields="end_date =\n",
        )

        model = ModelStore(config_dir=tmp_path, today=self._TODAY).load("MODEL")

        assert model.end_date == self._TODAY
        assert model.open_run is True

    @pytest.mark.parametrize(
        ("configured_end", "expected"),
        [
            ("2026-08-03", False),
            ("2026-08-04", True),
            ("2026-12-31", True),
        ],
    )
    def test_open_run_uses_resolved_end_against_injected_today(
        self,
        tmp_path: Path,
        configured_end: str,
        expected: bool,
    ) -> None:
        _write_ini(
            tmp_path / "defaults.ini",
            _required_defaults_ini(end_date=configured_end),
        )
        _write_minimal_asset_model(tmp_path / "model.ini")

        model = ModelStore(config_dir=tmp_path, today=self._TODAY).load("MODEL")

        assert model.open_run is expected

    def test_blank_start_date_still_raises(self, tmp_path: Path) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(
            tmp_path / "model.ini",
            fields="start_date =\n",
        )

        with pytest.raises(ModelError) as exc_info:
            ModelStore(config_dir=tmp_path, today=self._TODAY).load("MODEL")

        message = str(exc_info.value)
        assert "start_date" in message
        assert "missing or empty" in message

    def test_malformed_end_date_still_raises(self, tmp_path: Path) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(
            tmp_path / "model.ini",
            fields="end_date: 08/04/2026\n",
        )

        with pytest.raises(ModelError) as exc_info:
            ModelStore(config_dir=tmp_path, today=self._TODAY).load("MODEL")

        message = str(exc_info.value)
        assert "end_date" in message
        assert "not a valid date" in message

    def test_omitted_clock_uses_real_today(self, tmp_path: Path) -> None:
        _write_ini(
            tmp_path / "defaults.ini",
            _required_defaults_ini(omitted_key="end_date"),
        )
        _write_minimal_asset_model(tmp_path / "model.ini")

        before = date.today()
        model = ModelStore(config_dir=tmp_path).load("MODEL")
        after = date.today()

        assert before <= model.end_date <= after
        assert model.open_run is True


class TestSourceOverride:
    @staticmethod
    def _assert_pv_tdm(model: Model) -> None:
        assert model.source == "PV"
        ticker_lists = (
            model.possession_tickers,
            model.offensive_tickers,
            model.defensive_tickers,
        )
        assert all(tc.source == "PV" for items in ticker_lists for tc in items)
        assert model.benchmark_ticker.source == "PV"
        assert model.risk_free_ticker.source == "PV"
        assert model.risk_free_ticker.ticker == "CASHX"

        # The committed example TDM suppresses its backfill chains (trailing
        # >, #70), so the override rewrites sources but no chain nodes exist.
        spy = model.offensive_tickers[0]
        assert spy.ticker == "SPY"
        assert spy.source == "PV"
        assert spy.backfill is None

    def test_load_applies_source_override_during_hydration(self):
        store = ModelStore()
        original = store.load("configs/tdm.ini:TDM")
        model = store.load(
            "configs/tdm.ini:TDM",
            source_override=" pv ",
        )

        assert original.source == "YF"
        assert original.risk_free_ticker.source == "YF"
        assert original.risk_free_ticker.ticker == "BIL"
        self._assert_pv_tdm(model)

    def test_load_section_applies_source_override_during_hydration(self):
        model = ModelStore().load_section(
            Path("configs/tdm.ini"),
            "TDM",
            source_override="PV",
        )

        self._assert_pv_tdm(model)

    def test_empty_source_override_raises_clear_error(self):
        with pytest.raises(ModelError, match="source must not be empty"):
            ModelStore().load("configs/tdm.ini:TDM", source_override="")

    @pytest.mark.parametrize(
        ("target", "source", "expected_tickers"),
        [
            (
                "configs/test/assets-test.ini:SPY-Test",
                "TIINGO",
                ["SPY"],
            ),
            (
                "configs/test/portfolios-test.ini:BH-Three-Funds-Test",
                "PV",
                ["VTSMX", "VGTSX", "VBMFX"],
            ),
        ],
    )
    def test_buy_and_hold_tickers_follow_source_override(
        self,
        target,
        source,
        expected_tickers,
    ):
        model = ModelStore().load(target, source_override=source)

        assert [tc.ticker for tc in model.tickers] == expected_tickers
        assert all(tc.source == source for tc in model.tickers)

    def test_explicit_source_prefix_remains_pinned(self, tmp_path):
        ini = _write_ini(
            tmp_path / "pinned.ini",
            (
                "[PINNED]\n"
                "description: explicit source\n"
                "strategy: ASSET\n"
                "ticker: FRED|DGS10\n"
            ),
        )

        model = ModelStore().load_section(
            ini,
            "PINNED",
            source_override="PV",
        )

        assert model.source == "PV"
        assert model.tickers[0].source == "FRED"
        assert model.tickers[0].ticker == "DGS10"


class TestRequiredDefaults:
    @pytest.mark.parametrize(
        "missing_key",
        [
            "source",
            "trading_frequency",
            "num_assets",
            "start_balance",
            "risk_free_ticker",
            "benchmark_ticker",
            "inflation_ticker",
        ],
    )
    def test_missing_required_default_names_key_and_configured_path(
        self,
        tmp_path: Path,
        missing_key: str,
    ) -> None:
        defaults_path = _write_ini(
            tmp_path / "defaults.ini",
            _required_defaults_ini(omitted_key=missing_key),
        )
        _write_minimal_asset_model(tmp_path / "model.ini")

        with pytest.raises(ModelError) as exc_info:
            ModelStore(config_dir=tmp_path).load("MODEL")

        message = str(exc_info.value)
        assert missing_key in message
        assert str(defaults_path) in message
        assert "missing or empty" in message

    def test_timestamp_format_is_not_required(self, tmp_path: Path) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(tmp_path / "model.ini")

        model = ModelStore(config_dir=tmp_path).load("MODEL")

        assert "timestamp_format" not in Model.__dataclass_fields__
        assert not hasattr(model, "timestamp_format")

    def test_stale_timestamp_format_is_inert(self, tmp_path: Path) -> None:
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(
            tmp_path / "model.ini",
            fields="timestamp_format: %Y%m%d_%H%M%S\n",
        )

        model = ModelStore(config_dir=tmp_path).load("MODEL")

        assert not hasattr(model, "timestamp_format")

    def test_source_override_succeeds_when_baseline_source_is_missing(
        self,
        tmp_path: Path,
    ) -> None:
        _write_ini(
            tmp_path / "defaults.ini",
            _required_defaults_ini(omitted_key="source"),
        )
        _write_minimal_asset_model(tmp_path / "model.ini")

        model = ModelStore(config_dir=tmp_path).load(
            "MODEL",
            source_override=" pv ",
        )

        assert model.source == "PV"
        assert model.tickers[0].source == "PV"
        assert model.benchmark_ticker.source == "PV"

    def test_empty_default_source_uses_required_default_error(
        self,
        tmp_path: Path,
    ) -> None:
        defaults_path = _write_ini(
            tmp_path / "defaults.ini",
            _required_defaults_ini(source=""),
        )
        _write_minimal_asset_model(tmp_path / "model.ini")

        with pytest.raises(ModelError) as exc_info:
            ModelStore(config_dir=tmp_path).load("MODEL")

        message = str(exc_info.value)
        assert "required configuration value 'source'" in message
        assert "missing or empty" in message
        assert str(defaults_path) in message
        assert "source must not be empty" not in message


_CONFIGURED_DEFAULTS = (
    "[DEFAULT]\n"
    "source: FRED\n"
    "trading_frequency: ME\n"
    "trade_execution: signal_close\n"
    "num_assets: 1\n"
    "risk_free_ticker: FRED|DTB3\n"
    "benchmark_ticker: SPY\n"
    "inflation_ticker: FRED|CPIAUCSL>FRED|CPIAUCNS\n"
    "start_date: 2020-01-01\n"
    "end_date: 2020-12-31\n"
    "start_balance: 10000\n"
)


class TestConfiguredModelRoot:
    def test_default_scan_defaults_and_backfills_share_configured_roots(
        self,
        tmp_path,
    ):
        config_dir = tmp_path / "models"
        config_dir.mkdir()
        _write_ini(config_dir / "defaults.ini", _CONFIGURED_DEFAULTS)
        _write_ini(
            config_dir / "backfills.ini",
            "[BACKFILLS]\nSPY = SPY>VFINX\n",
        )
        standard = _write_ini(
            config_dir / "standard.ini",
            "[STANDARD]\nstrategy: ASSET\ndescription: standard\ntickers: SPY\n",
        )
        store = ModelStore(config_dir=config_dir)

        assert store.resolve_all() == [(standard, "STANDARD")]
        model = store.load("STANDARD")
        assert model.source == "FRED"
        assert model.tickers[0].backfill.ticker == "VFINX"

    def test_per_call_config_dir_changes_scan_only(self, tmp_path):
        config_dir = tmp_path / "support"
        override_dir = tmp_path / "override-models"
        config_dir.mkdir()
        override_dir.mkdir()
        _write_ini(config_dir / "defaults.ini", _CONFIGURED_DEFAULTS)
        _write_ini(
            config_dir / "backfills.ini",
            "[BACKFILLS]\nSPY = SPY>VFINX\n",
        )
        _write_ini(
            override_dir / "override.ini",
            "[OVERRIDE]\nstrategy: ASSET\ndescription: override\ntickers: SPY\n",
        )

        store = ModelStore(config_dir=config_dir)
        model = store.load("OVERRIDE", config_dir=override_dir)

        assert model.source == "FRED"
        assert model.tickers[0].backfill.ticker == "VFINX"

    def test_missing_lookup_names_configured_scope(self, tmp_path):
        config_dir = tmp_path / "models"
        store = ModelStore(config_dir=config_dir)

        with pytest.raises(ModelError) as exc_info:
            store.resolve("MISSING")

        message = str(exc_info.value)
        assert str(config_dir) in message


class TestDefaultCascadeIsolation:
    """
    [DEFAULT] in one file cascades to its own sections but must not leak
    into a different file parsed independently in the same resolution call.
    """

    def test_file_local_default_cascades_within_file(self, tmp_path):
        _write_ini(
            tmp_path / "file1.ini",
            (
                "[DEFAULT]\n"
                "description: File1 Default Desc\n"
                "\n"
                "[S1]\n"
                "strategy: ASSET\n"
                "tickers: SPY\n"
            ),
        )
        model = make_model_store().load_section(tmp_path / "file1.ini", "S1")
        assert model.description == "File1 Default Desc"

    def test_file_local_default_does_not_leak_to_other_file(self, tmp_path):
        _write_ini(
            tmp_path / "file1.ini",
            (
                "[DEFAULT]\n"
                "description: File1 Default Desc\n"
                "\n"
                "[S1]\n"
                "strategy: ASSET\n"
                "tickers: SPY\n"
            ),
        )
        _write_ini(tmp_path / "file2.ini", ("[S2]\nstrategy: ASSET\ntickers: VOO\n"))
        with pytest.raises(ModelError, match="description"):
            make_model_store().load_section(tmp_path / "file2.ini", "S2")

    def test_section_wins_over_file_default_wins_over_global_default(self, tmp_path):
        _write_ini(
            tmp_path / "cascade.ini",
            (
                "[DEFAULT]\n"
                "benchmark_ticker: QQQ\n"
                "\n"
                "[NO_OVERRIDE]\n"
                "strategy: ASSET\n"
                "description: no override\n"
                "tickers: SPY\n"
                "\n"
                "[WITH_OVERRIDE]\n"
                "strategy: ASSET\n"
                "description: with override\n"
                "tickers: SPY\n"
                "benchmark_ticker: VTI\n"
            ),
        )
        _write_ini(
            tmp_path / "plain.ini",
            ("[PLAIN]\nstrategy: ASSET\ndescription: plain\ntickers: SPY\n"),
        )
        store = make_model_store()
        # section wins over file-local [DEFAULT]
        assert (
            store.load_section(
                tmp_path / "cascade.ini", "WITH_OVERRIDE"
            ).benchmark_ticker.ticker
            == "VTI"
        )
        # file-local [DEFAULT] wins over global defaults.ini
        assert (
            store.load_section(
                tmp_path / "cascade.ini", "NO_OVERRIDE"
            ).benchmark_ticker.ticker
            == "QQQ"
        )
        # global defaults.ini wins when neither section nor file-local override it
        assert (
            store.load_section(tmp_path / "plain.ini", "PLAIN").benchmark_ticker.ticker
            == "SPY"
        )


class TestBareNameResolution:
    def test_one_match_resolves(self, tmp_path):
        _write_ini(
            tmp_path / "solo.ini",
            ("[SOLO]\nstrategy: ASSET\ndescription: solo model\ntickers: SPY\n"),
        )
        matches = make_model_store().resolve("SOLO", config_dir=tmp_path)
        assert len(matches) == 1
        assert matches[0] == (tmp_path / "solo.ini", "SOLO")

    def test_zero_matches_raises(self, tmp_path):
        with pytest.raises(ModelError, match="not found"):
            make_model_store().resolve("NOPE", config_dir=tmp_path)

    def test_matches_in_two_files_returns_both_tagged(self, tmp_path):
        _write_ini(
            tmp_path / "file_a.ini",
            ("[SHARED]\nstrategy: ASSET\ndescription: from file a\ntickers: SPY\n"),
        )
        _write_ini(
            tmp_path / "file_b.ini",
            ("[SHARED]\nstrategy: ASSET\ndescription: from file b\ntickers: VOO\n"),
        )
        matches = make_model_store().resolve("SHARED", config_dir=tmp_path)
        assert len(matches) == 2
        file_paths = {fp for fp, _ in matches}
        assert file_paths == {tmp_path / "file_a.ini", tmp_path / "file_b.ini"}
        assert all(sec == "SHARED" for _, sec in matches)

    def test_load_raises_ambiguous_error_on_two_matches(self, tmp_path):
        _write_ini(
            tmp_path / "file_a.ini",
            ("[SHARED]\nstrategy: ASSET\ndescription: a\ntickers: SPY\n"),
        )
        _write_ini(
            tmp_path / "file_b.ini",
            ("[SHARED]\nstrategy: ASSET\ndescription: b\ntickers: VOO\n"),
        )
        with pytest.raises(ModelError, match="ambiguous"):
            make_model_store().load("SHARED", config_dir=tmp_path)


class TestFilenameResolution:
    def test_resolves_every_section_in_file(self, tmp_path):
        _write_ini(
            tmp_path / "multi.ini",
            (
                "[A]\nstrategy: ASSET\ndescription: a\ntickers: SPY\n\n"
                "[B]\nstrategy: ASSET\ndescription: b\ntickers: VOO\n\n"
                "[C]\nstrategy: ASSET\ndescription: c\ntickers: VFINX\n"
            ),
        )
        matches = make_model_store().resolve("multi.ini", config_dir=tmp_path)
        assert len(matches) == 3
        assert {sec for _, sec in matches} == {"A", "B", "C"}
        assert all(fp == tmp_path / "multi.ini" for fp, _ in matches)


class TestFileSectionResolution:
    def test_resolves_exactly_one_regardless_of_ambiguity_elsewhere(self, tmp_path):
        _write_ini(
            tmp_path / "file_a.ini",
            ("[DUPLICATE]\nstrategy: ASSET\ndescription: a\ntickers: SPY\n"),
        )
        _write_ini(
            tmp_path / "file_b.ini",
            ("[DUPLICATE]\nstrategy: ASSET\ndescription: b\ntickers: VOO\n"),
        )
        target = f"{(tmp_path / 'file_a.ini').as_posix()}:DUPLICATE"
        matches = make_model_store().resolve(target)
        assert matches == [(tmp_path / "file_a.ini", "DUPLICATE")]

    def test_load_via_explicit_form_succeeds_despite_ambiguity(self, tmp_path):
        _write_ini(
            tmp_path / "file_a.ini",
            ("[DUPLICATE]\nstrategy: ASSET\ndescription: a\ntickers: SPY\n"),
        )
        _write_ini(
            tmp_path / "file_b.ini",
            ("[DUPLICATE]\nstrategy: ASSET\ndescription: b\ntickers: VOO\n"),
        )
        target = f"{(tmp_path / 'file_b.ini').as_posix()}:DUPLICATE"
        model = make_model_store().load(target)
        assert model.description == "b"


class TestResolutionCaseInsensitivity:
    def test_bare_name_case_insensitive(self, tmp_path):
        _write_ini(
            tmp_path / "tdm.ini",
            (
                "[TDM-ETF]\nstrategy: XDM\ndescription: tdm\nindicators: LBP\n"
                "offensive_tickers: SPY\ndefensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
            ),
        )
        store = make_model_store()
        for variant in ("TDM-ETF", "tdm-etf", "Tdm-Etf"):
            matches = store.resolve(variant, config_dir=tmp_path)
            assert matches == [(tmp_path / "tdm.ini", "TDM-ETF")]

    def test_filename_case_insensitive(self, tmp_path):
        _write_ini(
            tmp_path / "Assets.ini",
            ("[VFINX]\nstrategy: ASSET\ndescription: v\ntickers: VFINX\n"),
        )
        store = make_model_store()
        for variant in ("Assets.ini", "assets.ini", "ASSETS.INI"):
            matches = store.resolve(variant, config_dir=tmp_path)
            assert matches == [(tmp_path / "Assets.ini", "VFINX")]


# ---------------------------------------------------------------------------
# Hydration validation — strategy-level requirements
# ---------------------------------------------------------------------------


class TestHydrationValidation:
    def test_unknown_strategy_raises(self, tmp_path):
        _write_ini(
            tmp_path / "bad.ini",
            ("[BAD]\ndescription: bad\nstrategy: FOO\ntickers: SPY\n"),
        )
        with pytest.raises(ModelError, match="unknown strategy"):
            make_model_store().load("BAD", tmp_path)

    def test_asset_without_tickers_raises(self, tmp_path):
        """ASSET must declare its traded asset — fail at hydration, not with
        an IndexError later in BuyAndHoldAsset."""
        _write_ini(
            tmp_path / "bad.ini", ("[BAD]\ndescription: no tickers\nstrategy: ASSET\n")
        )
        with pytest.raises(ModelError, match="exactly one ticker"):
            make_model_store().load("BAD", tmp_path)

    def test_asset_with_multiple_tickers_raises(self, tmp_path):
        """ASSET trades model.tickers[0] — a second ticker would be silently
        ignored, so hydration requires exactly one."""
        _write_ini(
            tmp_path / "bad.ini",
            ("[BAD]\ndescription: two tickers\nstrategy: ASSET\ntickers: GSG DBC\n"),
        )
        with pytest.raises(ModelError, match="exactly one ticker"):
            make_model_store().load("BAD", tmp_path)

    def test_asset_singular_ticker_alias(self, tmp_path):
        """'ticker:' (singular) is an ASSET-only INI alias hydrating into
        the canonical Model.tickers list."""
        _write_ini(
            tmp_path / "ok.ini",
            ("[OK]\ndescription: alias\nstrategy: ASSET\nticker: GSG\n"),
        )
        model = make_model_store().load("OK", tmp_path)
        assert [tc.ticker for tc in model.tickers] == ["GSG"]

    def test_asset_singular_ticker_alias_supports_source_prefix(self, tmp_path):
        """The alias goes through the full token grammar — SOURCE| works."""
        _write_ini(
            tmp_path / "ok.ini",
            ("[OK]\ndescription: alias\nstrategy: ASSET\nticker: YF|GSG\n"),
        )
        model = make_model_store().load("OK", tmp_path)
        assert model.tickers[0].ticker == "GSG"
        assert model.tickers[0].source == "YF"

    def test_asset_both_ticker_and_tickers_raises(self, tmp_path):
        _write_ini(
            tmp_path / "bad.ini",
            ("[BAD]\ndescription: both\nstrategy: ASSET\nticker: GSG\ntickers: DBC\n"),
        )
        with pytest.raises(ModelError, match="not both"):
            make_model_store().load("BAD", tmp_path)

    def test_singular_ticker_on_non_asset_raises(self, tmp_path):
        _write_ini(
            tmp_path / "bad.ini",
            (
                "[BAD]\ndescription: wrong strategy\nstrategy: PORTFOLIO\n"
                "ticker: GSG\nportfolio_weights: 100\n"
            ),
        )
        with pytest.raises(ModelError, match="only.*valid for ASSET"):
            make_model_store().load("BAD", tmp_path)

    def test_taa_missing_indicators_raises(self, tmp_path):
        """A TAA config without 'indicators: LBP' must fail at parse time —
        the documented guardrail (empty frames crash the Signal layer)."""
        _write_ini(
            tmp_path / "bad.ini",
            (
                "[BAD]\n"
                "description: no indicators\n"
                "strategy: XDM\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
            ),
        )
        with pytest.raises(ModelError, match="indicators: LBP"):
            make_model_store().load("BAD", tmp_path)

    def test_taa_indicators_case_insensitive_and_normalized(self, tmp_path):
        """Lowercase 'indicators: lbp' is accepted AND normalized to 'LBP' —
        the Indicator layer matches indicator keys case-sensitively, so
        hydration must hand it canonical uppercase values."""
        _write_ini(
            tmp_path / "ok.ini",
            (
                "[OK]\n"
                "description: lowercase indicators\n"
                "strategy: XDM\n"
                "indicators: lbp\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
            ),
        )
        model = make_model_store().load("OK", tmp_path)
        assert model.strategy == "XDM"
        assert model.indicators == ["LBP"]

    def test_asset_does_not_require_indicators(self, tmp_path):
        """B&H strategies bypass the Indicator layer — no indicators needed."""
        _write_ini(
            tmp_path / "ok.ini",
            ("[OK]\ndescription: asset\nstrategy: ASSET\ntickers: SPY\n"),
        )
        model = make_model_store().load("OK", tmp_path)
        assert model.indicators == []

    def test_breadth_with_rank_weighting_raises(self, tmp_path):
        """BREADTH counts scores > 0; RANK scores are always positive —
        the combination would be permanently offensive, so it fails fast."""
        _write_ini(
            tmp_path / "bad.ini",
            (
                "[BAD]\n"
                "description: breadth+rank\n"
                "strategy: BAA\n"
                "indicators: LBP\n"
                "possession_mode: BREADTH\n"
                "possession_tickers: VWO BND\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
                "lbp_weighting: RANK\n"
            ),
        )
        with pytest.raises(ModelError, match="BREADTH.*RANK"):
            make_model_store().load("BAD", tmp_path)

    def test_breadth_with_rank_possession_override_raises(self, tmp_path):
        """The guard checks the POSSESSION universe's resolved weighting —
        a RANK possession override with a PERF default still fails."""
        _write_ini(
            tmp_path / "bad.ini",
            (
                "[BAD]\n"
                "description: breadth+rank override\n"
                "strategy: BAA\n"
                "indicators: LBP\n"
                "possession_mode: BREADTH\n"
                "possession_tickers: VWO BND\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
                "possession_lbp_lengths: 1 3 6 12\n"
                "possession_lbp_units: M M M M\n"
                "possession_lbp_weights: 63 21 11 5\n"
                "possession_lbp_weighting: RANK\n"
            ),
        )
        with pytest.raises(ModelError, match="BREADTH.*RANK"):
            make_model_store().load("BAD", tmp_path)

    def test_breadth_with_rank_elsewhere_is_allowed(self, tmp_path):
        """RANK on the offensive universe is fine — only the possession
        universe's weighting matters to the BREADTH guard."""
        _write_ini(
            tmp_path / "ok.ini",
            (
                "[OK]\n"
                "description: breadth, rank offense\n"
                "strategy: BAA\n"
                "indicators: LBP\n"
                "possession_mode: BREADTH\n"
                "possession_tickers: VWO BND\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
                "offensive_lbp_lengths: 12\n"
                "offensive_lbp_units: M\n"
                "offensive_lbp_weights: 100\n"
                "offensive_lbp_weighting: RANK\n"
            ),
        )
        model = make_model_store().load("OK", tmp_path)
        assert model.taa_config.possession_mode == "BREADTH"

    def test_absolute_with_rank_weighting_is_allowed(self, tmp_path):
        _write_ini(
            tmp_path / "ok.ini",
            (
                "[OK]\n"
                "description: absolute+rank\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
                "lbp_weighting: RANK\n"
            ),
        )
        model = make_model_store().load("OK", tmp_path)
        assert model.taa_config.default_lbp.weighting == "RANK"

    def test_non_integer_lbp_lengths_raises(self, tmp_path):
        _write_ini(
            tmp_path / "bad.ini",
            (
                "[BAD]\n"
                "description: bad lengths\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 1 three 6\n"
            ),
        )
        with pytest.raises(ModelError, match="non-integer"):
            make_model_store().load("BAD", tmp_path)


# ---------------------------------------------------------------------------
# LBP parsing defaults — units, equal-split weights, weighting case
# ---------------------------------------------------------------------------


class TestLbpParsingDefaults:
    def _load(self, tmp_path, extra: str) -> Model:
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: lbp defaults\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                f"{extra}"
            ),
        )
        return make_model_store().load("M", tmp_path)

    def test_units_default_to_monthly(self, tmp_path):
        model = self._load(tmp_path, "lbp_lengths: 1 3 6\nlbp_weights: 33 33 34\n")
        assert model.taa_config.default_lbp.units == ["M", "M", "M"]

    def test_weights_default_equal_split_remainder_to_last(self, tmp_path):
        """100 // 3 = 33 each; the remainder (1) goes to the last slot so the
        sum is exactly 100."""
        model = self._load(tmp_path, "lbp_lengths: 1 3 6\nlbp_units: M M M\n")
        assert model.taa_config.default_lbp.weights == [33, 33, 34]
        assert sum(model.taa_config.default_lbp.weights) == 100

    def test_equal_weight_symbol_hydrates(self, tmp_path):
        model = self._load(
            tmp_path,
            "lbp_lengths: 1 3 6\nlbp_units: M M M\nlbp_weights: EQ\n",
        )
        assert model.taa_config.default_lbp.weights == [33, 33, 34]

    def test_reversed_weight_symbol_hydrates(self, tmp_path):
        model = self._load(
            tmp_path,
            "lbp_lengths: 1 3 6\nlbp_units: M M M\nlbp_weights: -EX\n",
        )
        assert model.taa_config.default_lbp.weights == [14, 29, 57]

    @pytest.mark.parametrize(
        ("symbol", "expected"),
        [
            ("BC", [25, 50, 25]),
            ("UC", [40, 20, 40]),
            ("FL", [36, 48, 16]),
        ],
    )
    def test_bell_weight_symbol_hydrates(self, tmp_path, symbol, expected):
        model = self._load(
            tmp_path,
            f"lbp_lengths: 1 3 6\nlbp_units: M M M\nlbp_weights: {symbol}\n",
        )
        assert model.taa_config.default_lbp.weights == expected

    def test_bell_weight_symbol_guard_names_field(self, tmp_path):
        with pytest.raises(ModelError, match="lbp_weights"):
            self._load(
                tmp_path,
                ("lbp_lengths: 1 2 3 4 5 6\nlbp_units: M M M M M M\nlbp_weights: FL\n"),
            )

    def test_kw_uses_default_monthly_units(self, tmp_path):
        model = self._load(
            tmp_path,
            "lbp_lengths: 1 3 6 12\nlbp_weights: KW\n",
        )
        assert model.taa_config.default_lbp.units == ["M", "M", "M", "M"]
        assert model.taa_config.default_lbp.weights == [63, 21, 11, 5]

    def test_explicit_integer_weights_unchanged(self, tmp_path):
        model = self._load(
            tmp_path,
            "lbp_lengths: 1 3 6\nlbp_units: M M M\nlbp_weights: 60 25 15\n",
        )
        assert model.taa_config.default_lbp.weights == [60, 25, 15]

    def test_unknown_weight_symbol_names_field_and_valid_symbols(self, tmp_path):
        with pytest.raises(ModelError) as exc_info:
            self._load(
                tmp_path,
                "lbp_lengths: 1 3 6\nlbp_units: M M M\nlbp_weights: ZZ\n",
            )
        message = str(exc_info.value)
        assert "lbp_weights" in message
        for symbol in ("EQ", "EX", "KW", "LL", "LS", "BC", "UC", "FL"):
            assert symbol in message

    def test_weighting_rank_uppercased(self, tmp_path):
        model = self._load(
            tmp_path,
            "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\nlbp_weighting: rank\n",
        )
        assert model.taa_config.default_lbp.weighting == "RANK"

    def test_invalid_weighting_names_field_and_raises(self, tmp_path):
        with pytest.raises(ModelError) as exc_info:
            self._load(
                tmp_path,
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\nlbp_weighting: FOO\n",
            )
        message = str(exc_info.value)
        assert "lbp_weighting" in message
        assert "must be PERF or RANK" in message

    def test_weighting_defaults_to_perf(self, tmp_path):
        model = self._load(
            tmp_path, "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
        )
        assert model.taa_config.default_lbp.weighting == "PERF"


# ---------------------------------------------------------------------------
# Per-universe LBP overrides
# ---------------------------------------------------------------------------


class TestPerUniverseLbpOverrides:
    @pytest.mark.parametrize(
        ("prefix", "attribute"),
        [
            ("possession_", "possession_lbp"),
            ("offensive_", "offensive_lbp"),
            ("defensive_", "defensive_lbp"),
        ],
    )
    def test_weight_symbol_hydrates_for_every_prefix(self, tmp_path, prefix, attribute):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: symbol override\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\n"
                "lbp_units: M\n"
                "lbp_weights: 100\n"
                f"{prefix}lbp_lengths: 1 3 6 12\n"
                f"{prefix}lbp_units: M M M M\n"
                f"{prefix}lbp_weights: KW\n"
            ),
        )
        model = make_model_store().load("M", tmp_path)
        config = getattr(model.taa_config, attribute)
        assert config is not None
        assert config.lengths == [1, 3, 6, 12]
        assert config.weights == [63, 21, 11, 5]

    def test_reversed_weight_symbol_hydrates_for_possession(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: reversed symbol override\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\n"
                "lbp_units: M\n"
                "lbp_weights: 100\n"
                "possession_lbp_lengths: 1 3 6\n"
                "possession_lbp_units: M M M\n"
                "possession_lbp_weights: -KW\n"
            ),
        )

        model = make_model_store().load("M", tmp_path)

        assert model.taa_config.possession_lbp is not None
        assert model.taa_config.possession_lbp.weights == [11, 22, 67]

    def test_reversed_fl_hydrates_against_possession_lengths(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: reversed bell symbol override\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\n"
                "lbp_units: M\n"
                "lbp_weights: 100\n"
                "possession_lbp_lengths: 1 3 6\n"
                "possession_lbp_units: M M M\n"
                "possession_lbp_weights: -FL\n"
            ),
        )

        model = make_model_store().load("M", tmp_path)

        assert model.taa_config.possession_lbp is not None
        assert model.taa_config.possession_lbp.weights == [16, 48, 36]

    def test_orphan_prefixed_weight_symbol_seeds_from_default(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: orphan symbol\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\n"
                "lbp_units: M\n"
                "lbp_weights: 100\n"
                "possession_lbp_weights: KW\n"
            ),
        )
        model = make_model_store().load("M", tmp_path)
        assert model.taa_config.possession_lbp is not None
        assert model.taa_config.possession_lbp.lengths == [12]
        assert model.taa_config.possession_lbp.units == ["M"]
        assert model.taa_config.possession_lbp.weights == [100]

    def test_known_symbol_error_names_prefixed_field(self, tmp_path):
        _write_ini(
            tmp_path / "bad.ini",
            (
                "[BAD]\n"
                "description: invalid symbol input\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\n"
                "lbp_units: M\n"
                "lbp_weights: 100\n"
                "possession_lbp_lengths: 0\n"
                "possession_lbp_units: M\n"
                "possession_lbp_weights: KW\n"
            ),
        )
        with pytest.raises(ModelError, match="possession_lbp_weights"):
            make_model_store().load("BAD", tmp_path)

    def test_override_fields_hydrate(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: overrides\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
                "offensive_lbp_lengths: 1 3 6\n"
                "offensive_lbp_units: M M M\n"
                "offensive_lbp_weights: 33 33 34\n"
            ),
        )
        model = make_model_store().load("M", tmp_path)
        assert model.taa_config.offensive_lbp is not None
        assert model.taa_config.offensive_lbp.lengths == [1, 3, 6]
        assert model.taa_config.defensive_lbp is None
        assert model.taa_config.possession_lbp is None

    def test_lbp_resolution_prefers_override(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: overrides\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\nlbp_units: M\nlbp_weights: 100\n"
                "offensive_lbp_lengths: 1 3 6\n"
                "offensive_lbp_units: M M M\n"
                "offensive_lbp_weights: 33 33 34\n"
            ),
        )
        model = make_model_store().load("M", tmp_path)
        assert model.taa_config.lbp(Universe.OFFENSIVE).lengths == [1, 3, 6]
        assert model.taa_config.lbp(Universe.DEFENSIVE).lengths == [12]

    def test_override_lengths_raise_warmup(self, tmp_path):
        """warmup_days derives across default and per-universe configs."""
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: overrides\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 6\nlbp_units: M\nlbp_weights: 100\n"
                "defensive_lbp_lengths: 24\n"
            ),
        )
        model = make_model_store().load("M", tmp_path)
        assert model.warmup_days == 775

    def test_mixed_units_compare_calendar_day_spans_across_all_configs(self, tmp_path):
        _write_ini(
            tmp_path / "mixed.ini",
            (
                "[MIXED]\n"
                "description: mixed units\n"
                "strategy: BAA\n"
                "indicators: LBP\n"
                "possession_tickers: VWO BND\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 24\nlbp_units: D\nlbp_weights: 100\n"
                "possession_lbp_lengths: 12\n"
                "possession_lbp_units: M\n"
                "possession_lbp_weights: 100\n"
                "offensive_lbp_lengths: 3\n"
                "offensive_lbp_units: M\n"
                "offensive_lbp_weights: 100\n"
                "defensive_lbp_lengths: 200\n"
                "defensive_lbp_units: D\n"
                "defensive_lbp_weights: 100\n"
            ),
        )

        model = make_model_store().load("MIXED", tmp_path)

        assert model.warmup_days == 403

    def test_weekly_unit_parses_and_derives_warmup(self, tmp_path):
        _write_ini(
            tmp_path / "weekly.ini",
            (
                "[WEEKLY]\n"
                "description: weekly unit\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "trading_frequency: W-FRI\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 10\n"
                "lbp_units: W\n"
                "lbp_weights: 100\n"
            ),
        )

        model = make_model_store().load("WEEKLY", tmp_path)

        assert model.taa_config.lbp(Universe.OFFENSIVE).units == ["W"]
        assert model.warmup_days == 88

    @pytest.mark.parametrize("unit", ["M", "W"])
    def test_bare_weekly_frequency_normalizes_to_friday(self, tmp_path, unit):
        _write_ini(
            tmp_path / "bare-weekly.ini",
            (
                "[BARE]\n"
                "description: bare weekly alias\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "trading_frequency: W\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 1\n"
                f"lbp_units: {unit}\n"
                "lbp_weights: 100\n"
            ),
        )

        assert make_model_store().load("BARE", tmp_path).trading_frequency == "W-FRI"

    @pytest.mark.parametrize("trading_frequency", ["ME", "D", "W-SAT", "W-SUN"])
    def test_weekly_unit_requires_weekly_frequency(self, tmp_path, trading_frequency):
        _write_ini(
            tmp_path / "invalid-weekly.ini",
            (
                "[INVALID]\n"
                "description: invalid weekly unit\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                f"trading_frequency: {trading_frequency}\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 1\n"
                "lbp_units: W\n"
                "lbp_weights: 100\n"
            ),
        )

        with pytest.raises(ModelError, match=r"default LBP units.*require a weekly"):
            make_model_store().load("INVALID", tmp_path)

    def test_weekly_per_universe_unit_requires_weekly_frequency(self, tmp_path):
        _write_ini(
            tmp_path / "invalid-offensive-weekly.ini",
            (
                "[INVALID]\n"
                "description: invalid weekly override\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "trading_frequency: ME\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 1\n"
                "lbp_units: M\n"
                "lbp_weights: 100\n"
                "offensive_lbp_units: W\n"
            ),
        )

        with pytest.raises(ModelError, match=r"offensive LBP units.*require a weekly"):
            make_model_store().load("INVALID", tmp_path)

    def test_mixed_weekly_warmup_uses_maximum_term(self, tmp_path):
        _write_ini(
            tmp_path / "mixed-weekly.ini",
            (
                "[MIXED]\n"
                "description: mixed weekly warmup\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "trading_frequency: W-THU\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 10 2 30\n"
                "lbp_units: W M D\n"
                "lbp_weights: 34 33 33\n"
            ),
        )

        assert make_model_store().load("MIXED", tmp_path).warmup_days == 93

    def test_unknown_lbp_unit_fails_during_hydration(self, tmp_path):
        _write_ini(
            tmp_path / "unknown-unit.ini",
            (
                "[UNKNOWN]\n"
                "description: unknown unit\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 12\n"
                "lbp_units: Q\n"
                "lbp_weights: 100\n"
            ),
        )

        with pytest.raises(ModelError, match=r"lbp_units must be one of.*'Q'"):
            make_model_store().load("UNKNOWN", tmp_path)

    def test_incomplete_overrides_without_default_raises(self, tmp_path):
        _write_ini(
            tmp_path / "bad.ini",
            (
                "[BAD]\n"
                "description: incomplete\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "offensive_lbp_lengths: 1 3 6\n"
                "offensive_lbp_units: M M M\n"
                "offensive_lbp_weights: 33 33 34\n"
            ),
        )
        with pytest.raises(ModelError, match="per-universe LBP overrides"):
            make_model_store().load("BAD", tmp_path)


UNIVERSE_LBP_TARGETS = [
    ("possession_", "possession_lbp"),
    ("offensive_", "offensive_lbp"),
    ("defensive_", "defensive_lbp"),
]


class TestSeededPerUniverseLbp:
    def _load(self, tmp_path: Path, extra: str = "") -> Model:
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: seeded universe override\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 3 6 12\n"
                "lbp_units: M M M\n"
                "lbp_weights: 50 30 20\n"
                f"{extra}"
            ),
        )
        return make_model_store().load("M", tmp_path)

    @pytest.mark.parametrize(("prefix", "attribute"), UNIVERSE_LBP_TARGETS)
    def test_lengths_only_inherit_units_and_weights(
        self,
        tmp_path,
        prefix,
        attribute,
    ):
        model = self._load(tmp_path, f"{prefix}lbp_lengths: 1 3 6\n")

        config = getattr(model.taa_config, attribute)
        assert config is not None
        assert config.lengths == [1, 3, 6]
        assert config.units == ["M", "M", "M"]
        assert config.weights == [50, 30, 20]

    @pytest.mark.parametrize(("prefix", "attribute"), UNIVERSE_LBP_TARGETS)
    def test_equal_symbol_only_inherits_lengths_and_units(
        self,
        tmp_path,
        prefix,
        attribute,
    ):
        model = self._load(tmp_path, f"{prefix}lbp_weights: EQ\n")

        config = getattr(model.taa_config, attribute)
        assert config is not None
        assert config.lengths == [3, 6, 12]
        assert config.units == ["M", "M", "M"]
        assert config.weights == [33, 33, 34]

    @pytest.mark.parametrize(("prefix", "attribute"), UNIVERSE_LBP_TARGETS)
    def test_kw_uses_effective_lengths_and_units(
        self,
        tmp_path,
        prefix,
        attribute,
    ):
        model = self._load(
            tmp_path,
            (
                f"{prefix}lbp_lengths: 21 3 6\n"
                f"{prefix}lbp_units: D M M\n"
                f"{prefix}lbp_weights: KW\n"
            ),
        )

        config = getattr(model.taa_config, attribute)
        assert config is not None
        assert config.lengths == [21, 3, 6]
        assert config.units == ["D", "M", "M"]
        assert config.weights == [67, 22, 11]

    @pytest.mark.parametrize(("prefix", "attribute"), UNIVERSE_LBP_TARGETS)
    def test_weighting_only_inherits_other_fields(
        self,
        tmp_path,
        prefix,
        attribute,
    ):
        model = self._load(tmp_path, f"{prefix}lbp_weighting: RANK\n")

        config = getattr(model.taa_config, attribute)
        assert config is not None
        assert config.lengths == [3, 6, 12]
        assert config.units == ["M", "M", "M"]
        assert config.weights == [50, 30, 20]
        assert config.weighting == "RANK"

    def test_invalid_seeded_weighting_names_prefixed_field(self, tmp_path):
        with pytest.raises(ModelError) as exc_info:
            self._load(tmp_path, "possession_lbp_weighting: FOO\n")

        message = str(exc_info.value)
        assert "possession_lbp_weighting" in message
        assert "must be PERF or RANK" in message

    def test_blank_seeded_weighting_inherits_rank_default(self, tmp_path):
        model = self._load(
            tmp_path,
            (
                "lbp_weighting: RANK\n"
                "possession_lbp_lengths: 3 6 12\n"
                "possession_lbp_weighting:\n"
            ),
        )

        assert model.taa_config.possession_lbp is not None
        assert model.taa_config.possession_lbp.weighting == "RANK"

    def test_numeric_weights_without_lengths_are_applied(self, tmp_path):
        model = self._load(tmp_path, "offensive_lbp_weights: 60 30 10\n")

        assert model.taa_config.offensive_lbp is not None
        assert model.taa_config.offensive_lbp.lengths == [3, 6, 12]
        assert model.taa_config.offensive_lbp.weights == [60, 30, 10]

    @pytest.mark.parametrize(("prefix", "attribute"), UNIVERSE_LBP_TARGETS)
    def test_count_mismatch_names_universe_and_prefixed_keys(
        self,
        tmp_path,
        prefix,
        attribute,
    ):
        with pytest.raises(ModelError) as exc_info:
            self._load(tmp_path, f"{prefix}lbp_lengths: 1 3\n")

        message = str(exc_info.value)
        universe = attribute.removesuffix("_lbp")
        assert f"{universe} LBP" in message
        assert "(got 2, 3, 3)" in message
        assert f"{prefix}lbp_lengths" in message
        assert f"{prefix}lbp_units" in message
        assert f"{prefix}lbp_weights" in message

    def test_lowercase_possession_rank_is_rejected_for_breadth(self, tmp_path):
        with pytest.raises(ModelError, match="BREADTH.*RANK"):
            self._load(
                tmp_path,
                ("possession_mode: BREADTH\npossession_lbp_weighting: rank\n"),
            )

    def test_file_default_prefixed_value_triggers_override(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[DEFAULT]\n"
                "offensive_lbp_weights: 60 30 10\n"
                "\n"
                "[M]\n"
                "description: inherited universe override\n"
                "strategy: XDM\n"
                "indicators: LBP\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "lbp_lengths: 3 6 12\n"
                "lbp_units: M M M\n"
                "lbp_weights: 50 30 20\n"
            ),
        )

        model = make_model_store().load("M", tmp_path)

        assert model.taa_config.offensive_lbp is not None
        assert model.taa_config.offensive_lbp.weights == [60, 30, 10]

    def test_blank_prefixed_value_does_not_trigger_override(self, tmp_path):
        model = self._load(tmp_path, "offensive_lbp_weights:\n")
        assert model.taa_config.offensive_lbp is None

    def test_no_default_lengths_only_use_independent_defaults(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: no default lengths only\n"
                "strategy: BAA\n"
                "indicators: LBP\n"
                "possession_tickers: VWO BND\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "possession_lbp_lengths: 1 3 6\n"
                "offensive_lbp_lengths: 1 3 6\n"
                "defensive_lbp_lengths: 1 3 6\n"
            ),
        )

        model = make_model_store().load("M", tmp_path)

        for attribute in (
            "possession_lbp",
            "offensive_lbp",
            "defensive_lbp",
        ):
            config = getattr(model.taa_config, attribute)
            assert config is not None
            assert config.units == ["M", "M", "M"]
            assert config.weights == [33, 33, 34]
            assert config.weighting == "PERF"

    def test_invalid_no_default_weighting_names_prefixed_field(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: invalid no-default weighting\n"
                "strategy: BAA\n"
                "indicators: LBP\n"
                "possession_tickers: VWO BND\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "possession_lbp_lengths: 1 3 6\n"
                "possession_lbp_weighting: FOO\n"
            ),
        )

        with pytest.raises(ModelError) as exc_info:
            make_model_store().load("M", tmp_path)
        message = str(exc_info.value)
        assert "possession_lbp_weighting" in message
        assert "must be PERF or RANK" in message

    def test_no_default_weights_only_raise(self, tmp_path):
        _write_ini(
            tmp_path / "m.ini",
            (
                "[M]\n"
                "description: no default weights only\n"
                "strategy: BAA\n"
                "indicators: LBP\n"
                "possession_tickers: VWO BND\n"
                "offensive_tickers: SPY\n"
                "defensive_tickers: AGG\n"
                "offensive_lbp_weights: 60 30 10\n"
            ),
        )

        with pytest.raises(ModelError, match="offensive_lbp_lengths.*no default"):
            make_model_store().load("M", tmp_path)

    @pytest.mark.parametrize(
        ("ini_extra", "cli_overrides"),
        [
            (
                "offensive_lbp_lengths: 1 3 6\n",
                {"offensive_lbp_lengths": [1, 3, 6]},
            ),
            (
                "offensive_lbp_weights: EQ\n",
                {"offensive_lbp_weights": "EQ"},
            ),
        ],
    )
    def test_ini_and_cli_seeded_configs_match(
        self,
        tmp_path,
        ini_extra,
        cli_overrides,
    ):
        from tassall.orchestrator import _apply_overrides

        ini_model = self._load(tmp_path, ini_extra)
        baseline = self._load(tmp_path)
        cli_model = _apply_overrides(
            baseline,
            cli_overrides,
            make_model_store(),
        )

        assert ini_model.taa_config.offensive_lbp == cli_model.taa_config.offensive_lbp

    def test_ini_and_cli_count_mismatch_share_counts_and_keep_hints(self, tmp_path):
        from tassall.orchestrator import _apply_overrides

        with pytest.raises(ModelError) as ini_exc_info:
            self._load(tmp_path, "offensive_lbp_lengths: 1 3\n")

        baseline = self._load(tmp_path)
        with pytest.raises(ModelError) as cli_exc_info:
            _apply_overrides(
                baseline,
                {"offensive_lbp_lengths": [1, 3]},
                make_model_store(),
            )

        assert type(ini_exc_info.value) is type(cli_exc_info.value) is ModelError
        assert "(got 2, 3, 3)" in str(ini_exc_info.value)
        assert "(got 2, 3, 3)" in str(cli_exc_info.value)
        assert "offensive_lbp_lengths" in str(ini_exc_info.value)
        assert "LBP fields for this target" in str(ini_exc_info.value)
        assert "Override flags for this target" in str(cli_exc_info.value)


class TestTrackedBaaLbpRegression:
    """Pin the shipped BAA examples to Keller's paper (SSRN 4166845), #356.

    The paper's B=1 ("defensive when at least one canary is bad") is breadth
    threshold 4 over four canaries here, because the engine's threshold counts
    the canaries that must be positive. Threshold 1 is the opposite rule.
    """

    CANARY = ["SPY", "VWO", "VEA", "BND"]
    DEFENSIVE = ["TIP", "DBC", "BIL", "IEF", "TLT", "LQD", "BND"]

    @pytest.mark.parametrize(
        ("key", "offensive", "held", "clean_from"),
        [
            ("BAA-Aggressive", ["QQQ", "VWO", "VEA", "BND"], 1, date(2003, 8, 1)),
            (
                "BAA-Balanced",
                "SPY QQQ IWM VGK EWJ VWO VNQ DBC GLD TLT HYG LQD".split(),
                6,
                date(2006, 4, 1),
            ),
        ],
    )
    def test_examples_follow_the_paper(self, key, offensive, held, clean_from):
        model = make_model_store().load(f"configs/baa.ini:{key}")
        taa = model.taa_config

        assert model.link.endswith("abstract_id=4166845")
        assert taa.possession_mode == "BREADTH"
        assert taa.possession_breadth_threshold == len(self.CANARY) == 4
        assert [t.ticker for t in model.possession_tickers] == self.CANARY
        assert [t.ticker for t in model.offensive_tickers] == offensive
        assert [t.ticker for t in model.defensive_tickers] == self.DEFENSIVE
        assert model.num_assets == held
        assert model.num_defensive_assets == 3
        # Every published example starts on the catalog's common baseline
        # (#373), which must not be earlier than this model's own fully-clean
        # window: a canary with no score would force the model defensive.
        assert model.start_date == date(2008, 7, 1) >= clean_from

    @pytest.mark.parametrize("key", ["BAA-Aggressive", "BAA-Balanced"])
    def test_per_universe_lbp_configs_and_warmup(self, key):
        model = make_model_store().load(f"configs/baa.ini:{key}")

        assert model.taa_config.default_lbp is None
        assert model.taa_config.possession_lbp == LbpConfig(
            lengths=[1, 3, 6, 12],
            units=["M", "M", "M", "M"],
            weights=[63, 21, 11, 5],
            weighting="PERF",
        )
        assert model.taa_config.offensive_lbp == LbpConfig(
            lengths=[12],
            units=["M"],
            weights=[100],
            weighting="PERF",
        )
        assert model.taa_config.defensive_lbp == LbpConfig(
            lengths=[12],
            units=["M"],
            weights=[100],
            weighting="PERF",
        )
        assert model.warmup_days == 403


# ---------------------------------------------------------------------------
# Ticker token errors
# ---------------------------------------------------------------------------


class TestTickerTokenErrors:
    def test_empty_source_prefix_raises(self):
        with pytest.raises(ModelError, match="source prefix is empty"):
            make_model_store()._parse_ticker("|SPY", "YF")

    def test_empty_ticker_raises(self):
        with pytest.raises(ModelError, match="ticker symbol is empty"):
            make_model_store()._parse_ticker("YF|", "YF")


# ---------------------------------------------------------------------------
# Backfill registry recursion guard
# ---------------------------------------------------------------------------


class TestBackfillRegistryRecursionGuard:
    def test_registry_tail_containing_primary_terminates(self):
        """A registry tail that mentions its own primary (BIL → ...>LZP|BIL)
        must not loop: registry lookup happens only for the head token."""
        store = make_model_store()
        store._backfill_registry.lookup = MagicMock(
            side_effect=lambda t: "FRED|DTB3>LZP|BIL" if t.upper() == "BIL" else None
        )
        tc = store._parse_ticker("BIL", "YF")

        assert tc.ticker == "BIL"
        assert tc.backfill.ticker == "DTB3"
        assert tc.backfill.source == "FRED"
        assert tc.backfill.backfill.ticker == "BIL"
        assert tc.backfill.backfill.source == "LZP"
        assert tc.backfill.backfill.backfill is None
        # The registry was consulted exactly once — for the head token only.
        store._backfill_registry.lookup.assert_called_once()


# ---------------------------------------------------------------------------
# resolve_all — the CLI --all backbone
# ---------------------------------------------------------------------------


class TestResolveAll:
    def test_enumerates_all_sections_sorted(self, tmp_path):
        _write_ini(
            tmp_path / "b.ini",
            (
                "[ZED]\nstrategy: ASSET\ndescription: z\ntickers: SPY\n\n"
                "[ALPHA]\nstrategy: ASSET\ndescription: a\ntickers: VOO\n"
            ),
        )
        _write_ini(
            tmp_path / "a.ini",
            ("[MID]\nstrategy: ASSET\ndescription: m\ntickers: VTI\n"),
        )
        matches = make_model_store().resolve_all(config_dir=tmp_path)
        assert matches == [
            (tmp_path / "a.ini", "MID"),
            (tmp_path / "b.ini", "ALPHA"),
            (tmp_path / "b.ini", "ZED"),
        ]

    def test_skips_defaults_and_registry_files(self, tmp_path):
        _write_ini(
            tmp_path / "defaults.ini",
            ("[SNEAKY]\nstrategy: ASSET\ndescription: s\ntickers: SPY\n"),
        )
        _write_ini(tmp_path / "backfills.ini", ("[BACKFILLS]\nSPY = SPY>VFINX\n"))
        _write_ini(tmp_path / "riskfree.ini", ("[RISK_FREE]\nYF = BIL\n"))
        _write_ini(
            tmp_path / "real.ini",
            ("[REAL]\nstrategy: ASSET\ndescription: r\ntickers: SPY\n"),
        )
        matches = make_model_store().resolve_all(config_dir=tmp_path)
        assert matches == [(tmp_path / "real.ini", "REAL")]

    def test_includes_nested_subdirectories(self, tmp_path):
        sub = tmp_path / "sub"
        sub.mkdir()
        _write_ini(
            sub / "nested.ini",
            ("[NESTED]\nstrategy: ASSET\ndescription: n\ntickers: SPY\n"),
        )
        matches = make_model_store().resolve_all(config_dir=tmp_path)
        assert matches == [(sub / "nested.ini", "NESTED")]


class TestExcludedStatusResolution:
    def test_library_default_is_non_filtering(self, tmp_path):
        ini = _write_ini(
            tmp_path / "models.ini",
            (
                "[ACTIVE]\nstrategy: ASSET\ndescription: active\ntickers: SPY\n\n"
                "[EXCLUDED]\nstrategy: ASSET\ndescription: excluded\n"
                "tickers: VOO\nstatus: excluded\n"
            ),
        )
        store = make_model_store()

        assert store.resolve_all(config_dir=tmp_path) == [
            (ini, "ACTIVE"),
            (ini, "EXCLUDED"),
        ]
        assert store.resolve("models.ini", config_dir=tmp_path) == [
            (ini, "ACTIVE"),
            (ini, "EXCLUDED"),
        ]

    def test_implicit_resolution_filters_only_excluded(self, tmp_path):
        ini = _write_ini(
            tmp_path / "models.ini",
            (
                "[BLANK]\nstatus:\n\n"
                "[BENCHMARK]\nstatus: benchmark\n\n"
                "[EXCLUDED]\nstatus: excluded\n"
            ),
        )
        store = make_model_store()
        expected_filtered = [(ini, "BENCHMARK"), (ini, "BLANK")]
        expected_all = [
            (ini, "BENCHMARK"),
            (ini, "BLANK"),
            (ini, "EXCLUDED"),
        ]

        assert (
            store.resolve_all(config_dir=tmp_path, with_excluded=False)
            == expected_filtered
        )
        assert (
            store.resolve_all(config_dir=tmp_path, with_excluded=True) == expected_all
        )
        assert store.resolve(
            "models.ini", config_dir=tmp_path, with_excluded=False
        ) == [(ini, "BLANK"), (ini, "BENCHMARK")]
        assert store.resolve("models.ini", config_dir=tmp_path, with_excluded=True) == [
            (ini, "BLANK"),
            (ini, "BENCHMARK"),
            (ini, "EXCLUDED"),
        ]

    def test_explicit_forms_ignore_filter_parameter(self, tmp_path):
        ini = _write_ini(tmp_path / "models.ini", "[EXCLUDED]\nstatus: excluded\n")
        store = make_model_store()

        for with_excluded in (False, True):
            assert store.resolve(
                "models.ini:EXCLUDED",
                config_dir=tmp_path,
                with_excluded=with_excluded,
            ) == [(ini, "EXCLUDED")]
            assert store.resolve(
                "EXCLUDED",
                config_dir=tmp_path,
                with_excluded=with_excluded,
            ) == [(ini, "EXCLUDED")]

    def test_all_excluded_filename_and_load_default(self, tmp_path):
        ini = _write_ini(
            tmp_path / "excluded.ini",
            (
                "[ONLY]\nstrategy: ASSET\ndescription: only\n"
                "tickers: SPY\nstatus: excluded\n"
            ),
        )
        store = make_model_store()

        assert (
            store.resolve(
                "excluded.ini",
                config_dir=tmp_path,
                with_excluded=False,
            )
            == []
        )
        assert store.resolve("excluded.ini", config_dir=tmp_path) == [(ini, "ONLY")]
        assert store.load("excluded.ini", config_dir=tmp_path).status == "excluded"

    def test_status_normalization_and_invalid_value(self, tmp_path):
        ini = _write_ini(
            tmp_path / "models.ini",
            "[MIXED]\nstatus:   ExClUdEd  \n\n[INVALID]\nstatus: retired\n",
        )
        store = make_model_store()

        assert store.resolve_all(config_dir=tmp_path, with_excluded=False) == [
            (ini, "INVALID")
        ]
        assert store.resolve(
            "models.ini", config_dir=tmp_path, with_excluded=False
        ) == [(ini, "INVALID")]

    def test_file_default_inheritance_matches_hydration(self, tmp_path):
        ini = _write_ini(
            tmp_path / "models.ini",
            (
                "[DEFAULT]\nstatus: excluded\n\n"
                "[INHERITED]\nstrategy: ASSET\ndescription: inherited\n"
                "tickers: SPY\n\n"
                "[OVERRIDE]\nstrategy: ASSET\ndescription: override\n"
                "tickers: VOO\nstatus: benchmark\n"
            ),
        )
        store = make_model_store()

        assert store.resolve_all(config_dir=tmp_path, with_excluded=False) == [
            (ini, "OVERRIDE")
        ]
        assert store.resolve(
            "models.ini", config_dir=tmp_path, with_excluded=False
        ) == [(ini, "OVERRIDE")]
        assert store.load_section(ini, "INHERITED").status == "excluded"
        assert store.load_section(ini, "OVERRIDE").status == "benchmark"

    def test_global_default_inheritance_matches_hydration(self, tmp_path):
        _write_ini(
            tmp_path / "defaults.ini",
            _CONFIGURED_DEFAULTS + "status: excluded\n",
        )
        ini = _write_ini(
            tmp_path / "models.ini",
            (
                "[INHERITED]\nstrategy: ASSET\ndescription: inherited\n"
                "tickers: SPY\n\n"
                "[OVERRIDE]\nstrategy: ASSET\ndescription: override\n"
                "tickers: VOO\nstatus: benchmark\n"
            ),
        )
        store = ModelStore(config_dir=tmp_path)

        assert store.resolve_all(with_excluded=False) == [(ini, "OVERRIDE")]
        assert store.resolve("models.ini", with_excluded=False) == [(ini, "OVERRIDE")]
        assert store.load_section(ini, "INHERITED").status == "excluded"

    def test_filter_does_not_mutate_cached_bare_name_index(self, tmp_path):
        ini = _write_ini(tmp_path / "models.ini", "[EXCLUDED]\nstatus: excluded\n")
        store = make_model_store()

        assert store.resolve_all(config_dir=tmp_path, with_excluded=False) == []
        assert store.resolve("EXCLUDED", config_dir=tmp_path) == [(ini, "EXCLUDED")]

    def test_cold_resolve_all_reads_each_model_file_once(self, tmp_path, monkeypatch):
        model_paths = [
            _write_ini(tmp_path / "a.ini", "[A]\nstatus: excluded\n"),
            _write_ini(tmp_path / "b.ini", "[B]\nstatus: benchmark\n"),
        ]
        store = make_model_store()
        read_counts = {path: 0 for path in model_paths}
        original_read = configparser.ConfigParser.read

        def counting_read(parser, filenames, encoding=None):
            paths = (
                [Path(filenames)]
                if isinstance(filenames, (str, Path))
                else [Path(filename) for filename in filenames]
            )
            for path in model_paths:
                read_counts[path] += paths.count(path)
            return original_read(parser, filenames, encoding=encoding)

        monkeypatch.setattr(configparser.ConfigParser, "read", counting_read)

        store.resolve_all(config_dir=tmp_path, with_excluded=False)

        assert read_counts == {path: 1 for path in model_paths}


# ---------------------------------------------------------------------------
# Resolution error paths
# ---------------------------------------------------------------------------


class TestResolutionErrorPaths:
    def test_empty_section_after_colon_raises(self, tmp_path):
        _write_ini(
            tmp_path / "f.ini", ("[S]\nstrategy: ASSET\ndescription: s\ntickers: SPY\n")
        )
        with pytest.raises(ModelError, match="empty section name"):
            make_model_store().resolve("f.ini:", config_dir=tmp_path)

    def test_missing_section_in_file_raises(self, tmp_path):
        _write_ini(
            tmp_path / "f.ini", ("[S]\nstrategy: ASSET\ndescription: s\ntickers: SPY\n")
        )
        with pytest.raises(ModelError, match="Section 'NOPE' not found"):
            make_model_store().resolve("f.ini:NOPE", config_dir=tmp_path)

    def test_missing_filename_raises(self, tmp_path):
        with pytest.raises(ModelError, match="File 'nope.ini' not found"):
            make_model_store().resolve("nope.ini", config_dir=tmp_path)

    def test_missing_explicit_path_raises(self):
        with pytest.raises(ModelError, match="not found"):
            make_model_store().resolve("no/such/dir/file.ini")

    def test_file_section_lookup_case_insensitive(self, tmp_path):
        _write_ini(
            tmp_path / "tdm.ini",
            ("[TDM-ETF]\nstrategy: ASSET\ndescription: t\ntickers: SPY\n"),
        )
        matches = make_model_store().resolve("tdm.ini:tdm-etf", config_dir=tmp_path)
        assert matches == [(tmp_path / "tdm.ini", "TDM-ETF")]

    def test_load_section_missing_section_raises(self, tmp_path):
        path = _write_ini(
            tmp_path / "f.ini", ("[S]\nstrategy: ASSET\ndescription: s\ntickers: SPY\n")
        )
        with pytest.raises(ModelError, match="not found"):
            make_model_store().load_section(path, "NOPE")


class TestOffCalendarSources:
    def test_absent_key_defaults_to_empty_list(self, tmp_path):
        _write_ini(tmp_path / "defaults.ini", _required_defaults_ini())
        _write_minimal_asset_model(tmp_path / "model.ini")

        model = ModelStore(config_dir=tmp_path).load("MODEL")

        assert model.off_calendar_sources == []

    def test_exact_source_qualified_tokens_are_hydrated(self, tmp_path):
        defaults = _required_defaults_ini() + (
            "off_calendar_sources: FRED|DTB3 YF|GC=F\n"
        )
        _write_ini(tmp_path / "defaults.ini", defaults)
        _write_minimal_asset_model(tmp_path / "model.ini")

        model = ModelStore(config_dir=tmp_path).load("MODEL")

        assert model.off_calendar_sources == ["FRED|DTB3", "YF|GC=F"]

    @pytest.mark.parametrize("token", ["GC=F", "|GC=F", "YF|", "YF|GC|F"])
    def test_invalid_token_shape_raises_model_error(self, tmp_path, token):
        defaults = _required_defaults_ini() + f"off_calendar_sources: {token}\n"
        _write_ini(tmp_path / "defaults.ini", defaults)
        _write_minimal_asset_model(tmp_path / "model.ini")

        with pytest.raises(ModelError, match="off_calendar_sources"):
            ModelStore(config_dir=tmp_path).load("MODEL")


class TestModelNameValidation:
    @staticmethod
    def _write_model(tmp_path: Path, name: str) -> tuple[ModelStore, Path]:
        _write_ini(tmp_path / "defaults.ini", _CONFIGURED_DEFAULTS)
        path = _write_ini(
            tmp_path / "models.ini",
            f"[{name}]\nstrategy: ASSET\ndescription: test\ntickers: SPY\n",
        )
        return ModelStore(config_dir=tmp_path), path

    @pytest.mark.parametrize(
        "name, match",
        [
            ("=GEM", "model name must not start with '='"),
            ("{=GEM}", "model name must not be wrapped as"),
            ("GEM!A1", "model name must not look like a cell reference"),
        ],
    )
    def test_formula_dispatched_names_are_rejected(
        self,
        tmp_path: Path,
        name: str,
        match: str,
    ) -> None:
        store, _ = self._write_model(tmp_path, name)

        with pytest.raises(ModelError, match=match):
            store.load(name)

    def test_leading_whitespace_is_rejected_by_exact_section_load(
        self, tmp_path: Path
    ) -> None:
        store, path = self._write_model(tmp_path, " GEM")

        with pytest.raises(ModelError, match="leading or trailing whitespace"):
            store.load_section(path, " GEM")

    def test_trailing_whitespace_is_rejected_after_file_expansion(
        self, tmp_path: Path
    ) -> None:
        store, path = self._write_model(tmp_path, "GEM ")

        assert store.resolve("models.ini") == [(path, "GEM ")]
        with pytest.raises(ModelError, match="leading or trailing whitespace"):
            store.load_section(path, "GEM ")

    def test_whitespace_only_name_is_rejected_by_exact_section_load(
        self, tmp_path: Path
    ) -> None:
        store, path = self._write_model(tmp_path, "  ")

        with pytest.raises(ModelError, match="leading or trailing whitespace"):
            store.load_section(path, "  ")

    def test_invalid_constituent_name_surfaces_its_model_error(
        self, tmp_path: Path
    ) -> None:
        _write_ini(tmp_path / "defaults.ini", _CONFIGURED_DEFAULTS)
        _write_ini(
            tmp_path / "models.ini",
            "[=GEM]\nstrategy: ASSET\ndescription: bad\ntickers: SPY\n"
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            "tickers: MODEL|=GEM AGG\nportfolio_weights: 50 50\n",
        )
        store = ModelStore(config_dir=tmp_path)

        with pytest.raises(ModelError, match="model name must not start with '='"):
            store.load("BLEND")

    @pytest.mark.parametrize(
        "name",
        [
            "GEM",
            "GEM!note",
            "GEM!a1",
            "{=GEM} suffix",
        ],
    )
    def test_safe_and_formula_near_miss_names_load(
        self, tmp_path: Path, name: str
    ) -> None:
        store, _ = self._write_model(tmp_path, name)

        assert store.load(name).key == name


class TestModelConstituentValidation:
    @staticmethod
    def _write_catalog(tmp_path: Path, sections: str) -> ModelStore:
        _write_ini(tmp_path / "defaults.ini", _CONFIGURED_DEFAULTS)
        _write_ini(tmp_path / "models.ini", sections)
        return ModelStore(config_dir=tmp_path)

    @staticmethod
    def _xdm_section(
        name: str,
        extra: str = "",
        *,
        offensive: str = "SPY",
        defensive: str = "AGG",
    ) -> str:
        return (
            f"[{name}]\nstrategy: XDM\ndescription: {name}\n"
            f"indicators: LBP\noffensive_tickers: {offensive}\n"
            f"defensive_tickers: {defensive}\nlbp_lengths: 12\n"
            f"lbp_units: M\nlbp_weights: 100\n{extra}"
        )

    def test_model_token_bypasses_backfill_registry(self) -> None:
        store = make_model_store()
        store._backfill_registry.lookup = MagicMock(return_value="PV|SHOULD-NOT-LOAD")

        config = store._parse_ticker("model|Core", "YF")

        assert config == TickerConfig(ticker="Core", source="MODEL")
        store._backfill_registry.lookup.assert_not_called()

    def test_model_token_bypasses_riskfree_alias(self) -> None:
        config = make_model_store()._parse_ticker("MODEL|RISKFREE", "YF")

        assert config == TickerConfig(ticker="RISKFREE", source="MODEL")

    @pytest.mark.parametrize(
        "token, match",
        [
            ("MODEL|Core>", "backfills"),
            ("MODEL|Core>PV|SPY", "backfills"),
            ("MODEL|Core:2020-01-01:", "valid_from"),
            ("SPY>MODEL|Core", "backfill chains"),
            ("SPY>VFINX>MODEL|Core", "backfill chains"),
        ],
    )
    def test_model_token_rejects_backfills_and_validity(
        self, token: str, match: str
    ) -> None:
        with pytest.raises(ModelError, match=match):
            make_model_store()._parse_ticker(token, "YF")

    @pytest.mark.parametrize(
        "sections, match",
        [
            (
                "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: MODEL|OTHER\n"
                "[OTHER]\nstrategy: ASSET\ndescription: other\ntickers: SPY\n",
                "tickers",
            ),
        ],
    )
    def test_model_token_placement_is_restricted(
        self, tmp_path: Path, sections: str, match: str
    ) -> None:
        store = self._write_catalog(tmp_path, sections)
        target = (
            "CORE"
            if sections.startswith("[CORE]\nstrategy: ASSET")
            and "MODEL|OTHER" in sections
            else "BLEND"
        )

        with pytest.raises(ModelError, match=match):
            store.load(target)

    def test_benchmark_reference_is_legal_on_non_portfolio(
        self, tmp_path: Path
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: VOO\n"
            + self._xdm_section("HOST", "benchmark_ticker: MODEL|CORE\n"),
        )

        model = store.load("HOST")

        assert model.benchmark_ticker == TickerConfig("CORE", source="MODEL")

    def test_benchmark_reference_rejects_next_close_host_at_load(
        self, tmp_path: Path
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: VOO\n"
            + self._xdm_section(
                "HOST",
                "benchmark_ticker: MODEL|CORE\ntrade_execution: next_close\n",
            ),
        )

        with pytest.raises(ModelError, match="trade_execution"):
            store.load("HOST")

    @pytest.mark.parametrize(
        "field",
        [
            "tickers",
            "possession_tickers",
            "offensive_tickers",
            "defensive_tickers",
            "risk_free_ticker",
            "inflation_ticker",
        ],
    )
    def test_non_benchmark_reference_placement_stays_restricted(
        self,
        tmp_path: Path,
        field: str,
    ) -> None:
        extra = f"{field}: MODEL|CORE\n"
        offensive = "MODEL|CORE" if field == "offensive_tickers" else "SPY"
        defensive = "MODEL|CORE" if field == "defensive_tickers" else "AGG"
        if field in {"offensive_tickers", "defensive_tickers"}:
            extra = ""
        store = self._write_catalog(
            tmp_path,
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: VOO\n"
            + self._xdm_section(
                "HOST",
                extra,
                offensive=offensive,
                defensive=defensive,
            ),
        )

        with pytest.raises(ModelError, match=field):
            store.load("HOST")

    def test_benchmark_self_reference_is_case_insensitive(self, tmp_path: Path) -> None:
        store = self._write_catalog(
            tmp_path,
            "[HOST]\nstrategy: ASSET\ndescription: host\ntickers: SPY\n"
            "benchmark_ticker: MODEL|host\n",
        )

        with pytest.raises(ModelError, match="cannot reference itself"):
            store.load("HOST")

    def test_benchmark_reference_must_be_flat(self, tmp_path: Path) -> None:
        store = self._write_catalog(
            tmp_path,
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: SPY\n"
            "[INNER]\nstrategy: PORTFOLIO\ndescription: inner\n"
            "tickers: MODEL|CORE AGG\nportfolio_weights: 50 50\n"
            "[HOST]\nstrategy: ASSET\ndescription: host\ntickers: VOO\n"
            "benchmark_ticker: MODEL|INNER\n",
        )

        with pytest.raises(ModelError, match="nested blends"):
            store.load("HOST")

    @pytest.mark.parametrize(
        "host_frequency, constituent_frequency, should_pass",
        [
            ("ME", "W-FRI", True),
            ("D", "W-FRI", False),
            ("W-FRI", "W-THU", False),
            ("ME", "QE", False),
            ("QE", "ME", False),
        ],
    )
    def test_benchmark_reference_cadence_rules(
        self,
        tmp_path: Path,
        host_frequency: str,
        constituent_frequency: str,
        should_pass: bool,
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: SPY\n"
            f"trading_frequency: {constituent_frequency}\n"
            "[HOST]\nstrategy: ASSET\ndescription: host\ntickers: VOO\n"
            "benchmark_ticker: MODEL|CORE\n"
            f"trading_frequency: {host_frequency}\n",
        )

        if should_pass:
            assert store.load("HOST").key == "HOST"
        else:
            with pytest.raises(ModelError, match="frequency|domain"):
                store.load("HOST")

    @pytest.mark.parametrize(
        "reference, host_ticker, match",
        [
            ("CORE", "CORE", "reserved output"),
            ("Metrics", "VOO", "reserved output"),
            ("Read Me", "VOO", "reserved output"),
            ("Possession Signals", "VOO", "reserved output"),
            ("Offensive Signals", "VOO", "reserved output"),
            ("Defensive Signals", "VOO", "reserved output"),
            ("Bad/Name", "VOO", "safe Excel"),
        ],
    )
    def test_benchmark_reference_name_validation(
        self,
        tmp_path: Path,
        reference: str,
        host_ticker: str,
        match: str,
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            f"[{reference}]\nstrategy: ASSET\ndescription: core\ntickers: SPY\n"
            "[HOST]\nstrategy: ASSET\ndescription: host\n"
            f"tickers: {host_ticker}\nbenchmark_ticker: MODEL|{reference}\n",
        )

        with pytest.raises(ModelError, match=match):
            store.load("HOST")

    @pytest.mark.parametrize(
        "benchmark, should_pass",
        [("Core", True), ("core", False)],
    )
    def test_benchmark_may_match_constituent_with_identical_spelling(
        self,
        tmp_path: Path,
        benchmark: str,
        should_pass: bool,
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            "[Core]\nstrategy: ASSET\ndescription: core\ntickers: SPY\n"
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            "tickers: MODEL|Core AGG\nportfolio_weights: 50 50\n"
            f"benchmark_ticker: MODEL|{benchmark}\n",
        )

        if should_pass:
            assert store.load("BLEND").benchmark_ticker.ticker == "Core"
        else:
            with pytest.raises(ModelError, match="exact same spelling"):
                store.load("BLEND")

    def test_reference_resolution_uses_per_call_catalog(self, tmp_path: Path) -> None:
        default_root = tmp_path / "default"
        scoped_root = tmp_path / "scoped"
        default_root.mkdir()
        scoped_root.mkdir()
        _write_ini(default_root / "defaults.ini", _CONFIGURED_DEFAULTS)
        _write_ini(scoped_root / "defaults.ini", _CONFIGURED_DEFAULTS)
        _write_ini(
            scoped_root / "models.ini",
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: SPY\n"
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            "tickers: MODEL|CORE AGG\nportfolio_weights: 50 50\n",
        )

        model = ModelStore(config_dir=default_root).load("BLEND", scoped_root)

        assert model.tickers[0] == TickerConfig(ticker="CORE", source="MODEL")

    def test_ambiguous_reference_lists_locations_and_fix_hint(
        self, tmp_path: Path
    ) -> None:
        _write_ini(tmp_path / "defaults.ini", _CONFIGURED_DEFAULTS)
        _write_ini(
            tmp_path / "a.ini",
            "[CORE]\nstrategy: ASSET\ndescription: a\ntickers: SPY\n",
        )
        _write_ini(
            tmp_path / "b.ini",
            "[CORE]\nstrategy: ASSET\ndescription: b\ntickers: VOO\n",
        )
        _write_ini(
            tmp_path / "blend.ini",
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            "tickers: MODEL|CORE AGG\nportfolio_weights: 50 50\n",
        )

        with pytest.raises(
            ModelError,
            match=r"'CORE' is ambiguous - found in multiple files: "
            r".*a\.ini:CORE.*b\.ini:CORE"
            r".*unique section name for MODEL references",
        ):
            ModelStore(config_dir=tmp_path).load("BLEND")

    def test_self_reference_is_rejected_before_loading(self, tmp_path: Path) -> None:
        store = self._write_catalog(
            tmp_path,
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            "tickers: MODEL|BLEND AGG\nportfolio_weights: 50 50\n",
        )

        with pytest.raises(ModelError, match="cannot reference itself"):
            store.load("BLEND")

    def test_nested_reference_is_rejected_without_recursing(
        self, tmp_path: Path
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: SPY\n"
            "[INNER]\nstrategy: PORTFOLIO\ndescription: inner\n"
            "tickers: MODEL|CORE AGG\nportfolio_weights: 50 50\n"
            "[OUTER]\nstrategy: PORTFOLIO\ndescription: outer\n"
            "tickers: MODEL|INNER VOO\nportfolio_weights: 50 50\n",
        )

        with pytest.raises(ModelError, match="nested blends"):
            store.load("OUTER")

    @pytest.mark.parametrize(
        "reference, other, match",
        [
            ("Metrics", "AGG", "reserved output"),
            ("spy", "AGG", "reserved output"),
            ("'Core", "AGG", "safe Excel"),
            ("Bad/Name", "AGG", "safe Excel"),
            ("History", "AGG", "safe Excel"),
        ],
    )
    def test_reference_name_collisions_and_excel_safety(
        self,
        tmp_path: Path,
        reference: str,
        other: str,
        match: str,
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            f"[{reference}]\nstrategy: ASSET\ndescription: core\ntickers: VOO\n"
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            f"tickers: MODEL|{reference} {other}\nportfolio_weights: 50 50\n",
        )

        with pytest.raises(ModelError, match=match):
            store.load("BLEND")

    def test_signal_worksheet_names_are_reserved_for_model_references(
        self, tmp_path: Path
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: VOO\n",
        )
        model = store.load("CORE")

        assert {
            "possession signals",
            "offensive signals",
            "defensive signals",
        } <= store._reserved_reference_names(model)

    def test_retired_possession_worksheet_name_is_available(
        self, tmp_path: Path
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            "[Possession]\nstrategy: ASSET\ndescription: available\ntickers: VOO\n"
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            "tickers: MODEL|Possession AGG\nportfolio_weights: 50 50\n",
        )

        assert store.load("BLEND").tickers[0].ticker == "Possession"

    def test_duplicate_reference_is_case_insensitive(self, tmp_path: Path) -> None:
        store = self._write_catalog(
            tmp_path,
            "[Core]\nstrategy: ASSET\ndescription: core\ntickers: SPY\n"
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            "tickers: MODEL|Core MODEL|core\nportfolio_weights: 50 50\n",
        )

        with pytest.raises(ModelError, match="'tickers' repeats Core"):
            store.load("BLEND")

    @pytest.mark.parametrize(
        "composite_frequency, constituent_frequency, should_pass",
        [
            ("ME", "W-FRI", True),
            ("D", "W-FRI", False),
            ("W-FRI", "W-THU", False),
            ("ME", "QE", False),
            ("QE", "ME", False),
        ],
    )
    def test_composite_cadence_domain_and_order(
        self,
        tmp_path: Path,
        composite_frequency: str,
        constituent_frequency: str,
        should_pass: bool,
    ) -> None:
        store = self._write_catalog(
            tmp_path,
            "[CORE]\nstrategy: ASSET\ndescription: core\ntickers: SPY\n"
            f"trading_frequency: {constituent_frequency}\n"
            "[BLEND]\nstrategy: PORTFOLIO\ndescription: blend\n"
            "tickers: MODEL|CORE AGG\nportfolio_weights: 50 50\n"
            f"trading_frequency: {composite_frequency}\n",
        )

        if should_pass:
            assert store.load("BLEND").key == "BLEND"
        else:
            with pytest.raises(ModelError, match="frequency|domain"):
                store.load("BLEND")


@pytest.mark.parametrize(
    ("extra", "name"),
    [
        ("", "Inherited"),
        ("name:   Section title   ", "Section title"),
        ("name:", "STATUS-TEST"),
    ],
)
def test_name_inheritance(tmp_path, extra, name):
    ini = _write_status_model(tmp_path, extra)
    ini.write_text(
        "[DEFAULT]\nname: Inherited\n" + ini.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    model = make_model_store().load("STATUS-TEST", tmp_path)
    assert (model.key, model.name) == ("STATUS-TEST", name)


def test_model_name_without_ini_annotation(tmp_path):
    _write_status_model(tmp_path, "")
    model = make_model_store().load("STATUS-TEST", tmp_path)
    assert model.name == model.key == "STATUS-TEST"


@pytest.mark.parametrize("global_family", ["", "Global"])
def test_display_family_cascade(tmp_path, global_family):
    defaults = _required_defaults_ini("risk_free_ticker") + "risk_free_ticker: BIL\n"
    if global_family:
        defaults += f"family: {global_family}\n"
    _write_ini(tmp_path / "defaults.ini", defaults)
    cases = [
        ("first", "family: First\n", "", "First"),
        ("second", "family: Second\n", "", "Second"),
        (
            "section",
            "family: First\n",
            "family:   Lazy  portfolios   \n",
            "Lazy  portfolios",
        ),
        ("blank", "family: First\n", "family:\n", ""),
        ("inherit", "", "", global_family),
    ]
    store = ModelStore(config_dir=tmp_path)
    for name, file_defaults, fields, expected in cases:
        path = _write_minimal_asset_model(
            tmp_path / f"{name}.ini", file_defaults=file_defaults, fields=fields
        )
        assert store.load_section(path, "MODEL").family == expected
