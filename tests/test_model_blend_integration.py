"""Offline end-to-end coverage for MODEL constituents in PORTFOLIO."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import Model, RunSpec
from tassall.orchestrator import Orchestrator, _build_synthetic_series
from tests.fixtures import MODEL_BLEND_TEST

_CONFIG_DIR = Path("configs/test")
_CONSTITUENTS = ("Cash-Sleeve-Test", "Savings-Sleeve-Test")


def _orchestrator(tmp_path: Path) -> Orchestrator:
    return Orchestrator(
        cache_dir=tmp_path / "cache",
        config_dir=Path("configs"),
        data_dir=Path("data"),
        today=date(2022, 12, 31),
    )


def _csv_return(ticker: str, period: str) -> float:
    frame = pd.read_csv(Path("data/CSV") / f"{ticker}.csv")
    row = frame.loc[frame["date"] == period, "return"]
    return float(row.iloc[0])


class TestModelBlendIntegration:
    @pytest.mark.parametrize(
        "dates, values",
        [
            (["2020-01-31"], [11_000.0]),
            (["2020-01-10", "2020-01-31"], [10_500.0, 11_000.0]),
            (["2020-01-02", "2020-01-31"], [10_100.0, 11_000.0]),
        ],
    )
    def test_composite_boundary_anchor_preserves_first_month_return(
        self,
        dates: list[str],
        values: list[float],
    ) -> None:
        result = SimpleNamespace(
            portfolio_value=pd.Series(values, index=pd.DatetimeIndex(dates))
        )
        constituent = Model(
            name="SLEEVE",
            description="sleeve",
            strategy="ASSET",
            start_balance=10_000.0,
        )

        series, live_index = _build_synthetic_series(
            result,  # type: ignore[arg-type]
            constituent,
            "ME",
        )

        monthly_return = series.resample("ME").last().pct_change().dropna().iloc[0]
        assert np.isclose(monthly_return, 0.1)
        assert series.index[0] == pd.Timestamp("2019-12-31")
        assert series.iloc[0] == 1.0
        assert series.index[0] not in live_index

    def test_first_period_and_unified_columns(self, tmp_path: Path) -> None:
        orchestrator = _orchestrator(tmp_path)

        prices, result = orchestrator._run_loaded_model(
            MODEL_BLEND_TEST,
            "CSV-Blend-Test",
            _CONFIG_DIR,
        )

        expected = 0.5 * _csv_return("CASH", "2020-01-31") + 0.5 * _csv_return(
            "SAVINGS", "2020-01-31"
        )
        assert np.isclose(result.period_returns.iloc[0], expected)
        assert set(_CONSTITUENTS).issubset(result.period_returns_df.columns)
        assert set(_CONSTITUENTS).issubset(result.portfolio_values_df.columns)
        assert prices.prices.index.max().date() <= MODEL_BLEND_TEST.end_date

    def test_weight_sweep_reuses_each_constituent_once(self, tmp_path: Path) -> None:
        orchestrator = _orchestrator(tmp_path)
        specs = [
            RunSpec(
                model_name="CSV-Blend-Test",
                overrides={"portfolio_weights": weights},
                variant=str(weights),
            )
            for weights in ([50, 50], [60, 40])
        ]

        with patch.object(
            orchestrator,
            "_run_loaded_model",
            wraps=orchestrator._run_loaded_model,
        ) as run_model:
            records = orchestrator.run_batch(
                specs,
                config_dir=_CONFIG_DIR,
                output_dir=tmp_path / "output",
                workers=1,
            )

        names = [call.args[0].name for call in run_model.call_args_list]
        assert all(not record.failed for record in records)
        assert names.count("Cash-Sleeve-Test") == 1
        assert names.count("Savings-Sleeve-Test") == 1
        assert names.count("CSV-Blend-Test") == 2

    def test_workbook_uses_constituent_names_as_asset_tabs(
        self, tmp_path: Path
    ) -> None:
        openpyxl = pytest.importorskip("openpyxl")
        output_dir = tmp_path / "output"
        records = _orchestrator(tmp_path).run_batch(
            [RunSpec(model_name="CSV-Blend-Test")],
            config_dir=_CONFIG_DIR,
            excel_results=True,
            output_dir=output_dir,
        )

        assert not records[0].failed
        workbook_path = next(output_dir.glob("*.xlsx"))
        workbook = openpyxl.load_workbook(workbook_path, read_only=True)
        try:
            assert set(_CONSTITUENTS).issubset(workbook.sheetnames)
        finally:
            workbook.close()

    def test_parallel_sweep_matches_serial(self, tmp_path: Path) -> None:
        specs = [
            RunSpec(
                model_name="CSV-Blend-Test",
                overrides={"portfolio_weights": weights},
                variant=str(weights),
            )
            for weights in ([50, 50], [60, 40])
        ]
        serial = _orchestrator(tmp_path / "serial").run_batch(
            specs,
            config_dir=_CONFIG_DIR,
            output_dir=tmp_path / "serial-output",
            workers=1,
        )
        parallel = _orchestrator(tmp_path / "parallel").run_batch(
            specs,
            config_dir=_CONFIG_DIR,
            output_dir=tmp_path / "parallel-output",
            workers=2,
        )

        assert [record.failed for record in serial] == [False, False]
        assert [record.failed for record in parallel] == [False, False]
        assert np.allclose(
            [record.end_balance for record in serial],
            [record.end_balance for record in parallel],
        )
