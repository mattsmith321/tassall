from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

from tassall.market_data.sources.csv_source import CsvSource
from tassall.model_store.model_store import ModelError, ModelStore


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


class TestRiskFreeResolution:
    def test_builtin_map_resolves_without_registry_file(self, tmp_path: Path) -> None:
        store = ModelStore(config_dir=tmp_path)

        pv = store._parse_ticker("RISKFREE", "PV")
        tiingo = store._parse_ticker("RISKFREE", "TIINGO")
        yf = store._parse_ticker("RISKFREE", "YF")

        assert (pv.source, pv.ticker, pv.backfill) == ("PV", "CASHX", None)
        for resolved, source in ((tiingo, "TIINGO"), (yf, "YF")):
            assert resolved.source == source
            assert resolved.ticker == "BIL"
            assert resolved.backfill is None

    def test_bare_map_consults_bil_backfill_registry(self, tmp_path: Path) -> None:
        store = ModelStore(config_dir=tmp_path)
        store._backfill_registry.lookup = MagicMock(return_value="FRED|DTB3>LZP|BIL")

        resolved = store._parse_ticker("RISKFREE", "TIINGO")

        assert resolved.backfill is not None
        assert resolved.backfill.ticker == "DTB3"
        assert resolved.backfill.backfill is not None
        assert resolved.backfill.backfill.source == "LZP"
        assert resolved.backfill.backfill.ticker == "BIL"
        store._backfill_registry.lookup.assert_called_once_with("BIL")

    def test_resolved_bare_ticker_still_consults_backfill_registry(
        self, tmp_path: Path
    ) -> None:
        store = ModelStore(config_dir=tmp_path)
        store._backfill_registry.lookup = MagicMock(
            side_effect=lambda ticker: "OLDER" if ticker == "CASHX" else None
        )

        resolved = store._parse_ticker("RISKFREE", "PV")

        assert resolved.ticker == "CASHX"
        assert resolved.backfill is not None
        assert resolved.backfill.ticker == "OLDER"
        store._backfill_registry.lookup.assert_called_once_with("CASHX")

    def test_explicit_prefix_is_case_insensitive(self, tmp_path: Path) -> None:
        resolved = ModelStore(config_dir=tmp_path)._parse_ticker(
            "tiingo|riskfree", "PV"
        )

        assert resolved.source == "TIINGO"
        assert resolved.ticker == "BIL"

    def test_inline_empty_tail_suppresses_mapped_backfill(self, tmp_path: Path) -> None:
        resolved = ModelStore(config_dir=tmp_path)._parse_ticker("RISKFREE>", "YF")

        assert resolved.ticker == "BIL"
        assert resolved.backfill is None

    def test_inline_tail_overrides_mapped_backfill(self, tmp_path: Path) -> None:
        resolved = ModelStore(config_dir=tmp_path)._parse_ticker(
            "RISKFREE>FRED|DFF", "YF"
        )

        assert resolved.ticker == "BIL"
        assert resolved.backfill is not None
        assert resolved.backfill.source == "FRED"
        assert resolved.backfill.ticker == "DFF"

    def test_date_bounds_attach_to_resolved_head(self, tmp_path: Path) -> None:
        store = ModelStore(config_dir=tmp_path)
        store._backfill_registry.lookup = MagicMock(return_value="FRED|DTB3")

        resolved = store._parse_ticker("RISKFREE:2005-01-01:2020-12-31", "TIINGO")

        assert resolved.ticker == "BIL"
        assert resolved.valid_from == date(2005, 1, 1)
        assert resolved.valid_to == date(2020, 12, 31)
        assert resolved.backfill is not None
        assert resolved.backfill.valid_from is None
        assert resolved.backfill.valid_to is None

    def test_unmapped_source_raises_actionable_error(self, tmp_path: Path) -> None:
        store = ModelStore(config_dir=tmp_path)

        with pytest.raises(
            ModelError, match="no risk-free asset mapped for source 'FRED'"
        ):
            store._parse_ticker("RISKFREE", "FRED")

    def test_registry_file_overrides_builtin_case_insensitively(
        self, tmp_path: Path
    ) -> None:
        _write(
            tmp_path / "riskfree.ini",
            "[RISK_FREE]\ntiingo = SHY>FRED|DFF\n",
        )
        store = ModelStore(config_dir=tmp_path)

        resolved = store._parse_ticker("RISKFREE", "Tiingo")

        assert resolved.source == "TIINGO"
        assert resolved.ticker == "SHY"
        assert resolved.backfill is not None
        assert resolved.backfill.ticker == "DFF"

    def test_registry_guard_is_preserved_when_alias_is_inline_tail(
        self, tmp_path: Path
    ) -> None:
        store = ModelStore(config_dir=tmp_path)
        store._backfill_registry.lookup = MagicMock(return_value="OLDER")

        resolved = store._parse_ticker("SPY>PV|RISKFREE", "YF")

        assert resolved.backfill is not None
        assert resolved.backfill.ticker == "CASHX"
        assert resolved.backfill.backfill is None
        store._backfill_registry.lookup.assert_not_called()


@pytest.mark.parametrize(
    "mapping",
    [
        "PV = RISKFREE",
        "TIINGO = BIL>RISKFREE",
        "TIINGO = BIL>FRED|RISKFREE",
        "YF = YF|BIL",
        "PV = ",
    ],
)
def test_invalid_registry_mapping_raises_model_error(
    tmp_path: Path,
    mapping: str,
) -> None:
    _write(tmp_path / "riskfree.ini", f"[RISK_FREE]\n{mapping}\n")

    with pytest.raises(ModelError, match="RISK_FREE mapping"):
        ModelStore(config_dir=tmp_path)


class TestRiskFreeIntegration:
    def test_committed_map_resolves_per_source(self) -> None:
        store = ModelStore(config_dir=Path("configs"))

        # TIINGO maps to bare BIL and inherits the full registry chain.
        tiingo = store._parse_ticker("RISKFREE", "Tiingo")
        explicit_bil = store._parse_ticker("BIL", tiingo.source)
        assert tiingo == explicit_bil
        assert tiingo.backfill is not None
        assert (tiingo.backfill.source, tiingo.backfill.ticker) == ("FRED", "DTB3")
        assert tiingo.backfill.backfill is None

        # YF maps to bare BIL and inherits the full registry chain too (#268
        # lifted the #70-era trailing-> suppression).
        yf = store._parse_ticker("RISKFREE", "YF")
        assert (yf.source, yf.ticker) == ("YF", "BIL")
        assert yf.backfill is not None
        assert (yf.backfill.source, yf.backfill.ticker) == ("FRED", "DTB3")
        assert yf.backfill.backfill is None

        pv = store._parse_ticker("RISKFREE", "PV")
        assert (pv.source, pv.ticker) == ("PV", "CASHX")

    def test_riskfree_ini_is_skipped_by_both_scan_paths(self, tmp_path: Path) -> None:
        support_dir = tmp_path / "support"
        _write(
            support_dir / "riskfree.ini",
            "[RISK_FREE]\nYF = BIL>FRED|DTB3\n",
        )
        real = _write(
            support_dir / "models.ini",
            "[REAL]\nstrategy: ASSET\ndescription: real\nticker: SPY\n",
        )
        store = ModelStore(config_dir=support_dir)

        assert store.resolve_all() == [(real, "REAL")]

        scan_dir = tmp_path / "scan"
        scanned = _write(
            scan_dir / "models.ini",
            "[SCANNED]\nstrategy: ASSET\ndescription: scanned\nticker: SPY\n",
        )
        _write(
            scan_dir / "riskfree.ini",
            "[NOT-A-MODEL]\nstrategy: ASSET\ndescription: hidden\nticker: SPY\n",
        )
        assert store.resolve_all(config_dir=scan_dir) == [(scanned, "SCANNED")]

    def test_unpinned_tiingo_model_uses_source_conditional_default(
        self, tmp_path: Path
    ) -> None:
        _write(
            tmp_path / "defaults.ini",
            "[DEFAULT]\n"
            "source: Tiingo\n"
            "trading_frequency: ME\n"
            "num_assets: 1\n"
            "start_date: 2020-01-01\n"
            "end_date: 2020-12-31\n"
            "start_balance: 1000\n"
            "risk_free_ticker: RISKFREE\n"
            "benchmark_ticker: SPY\n"
            "inflation_ticker: FRED|CPIAUCSL>FRED|CPIAUCNS\n"
            "timestamp_format: %Y%m%d_%H%M%S\n",
        )
        _write(
            tmp_path / "model.ini",
            "[MODEL]\nstrategy: ASSET\ndescription: model\n"
            "source: Tiingo\nticker: SPY\n"
            "start_date: 2020-01-01\nend_date: 2020-12-31\n",
        )

        model = ModelStore(config_dir=tmp_path).load("MODEL")

        assert model.risk_free_ticker.source == "TIINGO"
        assert model.risk_free_ticker.ticker == "BIL"
        assert model.risk_free_ticker.backfill is None

    def test_cash_asset_loads_and_committed_csv_is_flat(self) -> None:
        model = ModelStore().load("CASH")
        prices = CsvSource(data_dir=Path("data")).fetch("CASH")

        assert model.tickers[0].source == "CSV"
        assert model.tickers[0].ticker == "CASH"
        assert np.allclose(prices["adj_close"].to_numpy(), 1.0)
