"""Tests for configured local-file private source data roots."""

from __future__ import annotations

import logging
import warnings
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from tassall.market_data.sources.private import register_private_sources
from tassall.market_data.sources.private._excel import (
    quiet_openpyxl_default_style,
)
from tassall.market_data.sources.private.lazyportfolioetf_source import (
    LazyPortfolioETFSource,
)
from tassall.market_data.sources.private.portfoliovisualizer_source import (
    PortfolioVisualizerSource,
)

# The exact openpyxl warning text emitted when a workbook omits its default
# style (see _excel.quiet_openpyxl_default_style).
_DEFAULT_STYLE_WARNING = "Workbook contains no default style, apply openpyxl's default"


class TestPortfolioVisualizerConfiguredPath:
    def test_reads_configured_directory_and_logs_path(self, tmp_path, caplog):
        file_path = tmp_path / "SPY.xlsx"
        file_path.touch()
        raw = pd.DataFrame({0: ["Monthly Returns", "Year", 2020, None]})
        monthly = pd.DataFrame(
            {
                "Year": [2020],
                "Month": [1],
                "Unused 1": [0],
                "Unused 2": [0],
                "Return": [0.01],
            }
        )
        source = PortfolioVisualizerSource(data_dir=tmp_path)

        with (
            patch(
                "tassall.market_data.sources.private.portfoliovisualizer_source."
                "pd.read_excel",
                side_effect=[raw, monthly],
            ) as read_excel,
            caplog.at_level(
                logging.DEBUG,
                logger=(
                    "tassall.market_data.sources.private.portfoliovisualizer_source"
                ),
            ),
        ):
            result = source._fetch_raw("SPY")

        assert len(result) == 1
        assert all(call.args[0] == file_path for call in read_excel.call_args_list)
        assert str(file_path) in caplog.text

    def test_missing_file_error_names_configured_directory(self, tmp_path):
        source = PortfolioVisualizerSource(data_dir=tmp_path)

        with pytest.raises(FileNotFoundError) as exc_info:
            source._fetch_raw("MISSING")

        assert str(tmp_path / "MISSING.xlsx") in str(exc_info.value)


class TestLazyPortfolioETFConfiguredPath:
    def test_reads_configured_directory_and_logs_path(self, tmp_path, caplog):
        file_path = tmp_path / "LazyPortfolioETF.xlsx"
        file_path.touch()
        workbook = MagicMock()
        workbook.sheet_names = ["SPY"]
        workbook.parse.return_value = pd.DataFrame(
            {
                "Year": [2020],
                "Return": [0],
                "Drawdown": [0],
                **{
                    month: [1.0]
                    for month in (
                        "Jan",
                        "Feb",
                        "Mar",
                        "Apr",
                        "May",
                        "Jun",
                        "Jul",
                        "Aug",
                        "Sep",
                        "Oct",
                        "Nov",
                        "Dec",
                    )
                },
            }
        )
        source = LazyPortfolioETFSource(data_dir=tmp_path)

        with (
            patch(
                "tassall.market_data.sources.private.lazyportfolioetf_source."
                "pd.ExcelFile",
                return_value=workbook,
            ) as excel_file,
            caplog.at_level(
                logging.DEBUG,
                logger=("tassall.market_data.sources.private.lazyportfolioetf_source"),
            ),
        ):
            result = source._fetch_raw("SPY")

        excel_file.assert_called_once_with(file_path)
        assert len(result) == 12
        assert str(file_path) in caplog.text

    def test_errors_name_configured_directory(self, tmp_path):
        source = LazyPortfolioETFSource(data_dir=tmp_path)
        expected_path = tmp_path / "LazyPortfolioETF.xlsx"

        with pytest.raises(FileNotFoundError) as exc_info:
            source._fetch_raw("MISSING")

        assert str(expected_path) in str(exc_info.value)

    def test_missing_sheet_error_names_configured_directory(self, tmp_path):
        file_path = tmp_path / "LazyPortfolioETF.xlsx"
        file_path.touch()
        workbook = MagicMock()
        workbook.sheet_names = []
        source = LazyPortfolioETFSource(data_dir=tmp_path)

        with (
            patch(
                "tassall.market_data.sources.private.lazyportfolioetf_source."
                "pd.ExcelFile",
                return_value=workbook,
            ),
            pytest.raises(FileNotFoundError) as exc_info,
        ):
            source._fetch_raw("MISSING")

        assert str(file_path) in str(exc_info.value)


class TestQuietOpenpyxlDefaultStyle:
    """Unit tests for the shared warning-suppression context manager."""

    def test_suppresses_default_style_warning(self):
        with warnings.catch_warnings(record=True) as recorded:
            warnings.simplefilter("always")
            with quiet_openpyxl_default_style():
                warnings.warn(_DEFAULT_STYLE_WARNING, UserWarning)

        assert recorded == []

    def test_unrelated_warnings_still_propagate(self):
        with warnings.catch_warnings(record=True) as recorded:
            warnings.simplefilter("always")
            with quiet_openpyxl_default_style():
                warnings.warn("some other openpyxl problem", UserWarning)

        assert len(recorded) == 1
        assert "some other openpyxl problem" in str(recorded[0].message)


class TestDefaultStyleWarningSuppressedAtReadSites:
    """The private sources must wrap their Excel reads so the benign
    "no default style" warning never escapes on a real fetch."""

    def test_portfoliovisualizer_read_suppresses_warning(self, tmp_path):
        file_path = tmp_path / "SPY.xlsx"
        file_path.touch()
        raw = pd.DataFrame({0: ["Monthly Returns", "Year", 2020, None]})
        monthly = pd.DataFrame(
            {
                "Year": [2020],
                "Month": [1],
                "Unused 1": [0],
                "Unused 2": [0],
                "Return": [0.01],
            }
        )
        returns = iter([raw, monthly])

        def emit_then_return(*args, **kwargs):
            warnings.warn(_DEFAULT_STYLE_WARNING, UserWarning)
            return next(returns)

        source = PortfolioVisualizerSource(data_dir=tmp_path)

        with (
            patch(
                "tassall.market_data.sources.private.portfoliovisualizer_source."
                "pd.read_excel",
                side_effect=emit_then_return,
            ),
            warnings.catch_warnings(record=True) as recorded,
        ):
            warnings.simplefilter("always")
            source._fetch_raw("SPY")

        assert not any(_DEFAULT_STYLE_WARNING in str(w.message) for w in recorded)

    def test_lazyportfolioetf_read_suppresses_warning(self, tmp_path):
        file_path = tmp_path / "LazyPortfolioETF.xlsx"
        file_path.touch()
        workbook = MagicMock()
        workbook.sheet_names = ["SPY"]
        workbook.parse.return_value = pd.DataFrame(
            {
                "Year": [2020],
                "Return": [0],
                "Drawdown": [0],
                **{
                    month: [1.0]
                    for month in (
                        "Jan",
                        "Feb",
                        "Mar",
                        "Apr",
                        "May",
                        "Jun",
                        "Jul",
                        "Aug",
                        "Sep",
                        "Oct",
                        "Nov",
                        "Dec",
                    )
                },
            }
        )

        def emit_then_return(*args, **kwargs):
            warnings.warn(_DEFAULT_STYLE_WARNING, UserWarning)
            return workbook

        source = LazyPortfolioETFSource(data_dir=tmp_path)

        with (
            patch(
                "tassall.market_data.sources.private.lazyportfolioetf_source."
                "pd.ExcelFile",
                side_effect=emit_then_return,
            ),
            warnings.catch_warnings(record=True) as recorded,
        ):
            warnings.simplefilter("always")
            source._fetch_raw("SPY")

        assert not any(_DEFAULT_STYLE_WARNING in str(w.message) for w in recorded)


class TestPrivateSourceRegistration:
    def test_configured_dirs_are_forwarded(self, tmp_path):
        registry = {}
        pv_dir = tmp_path / "pv"
        lzp_dir = tmp_path / "lzp"

        with (
            patch(
                "tassall.market_data.sources.private.PortfolioVisualizerSource"
            ) as pv_source,
            patch(
                "tassall.market_data.sources.private.LazyPortfolioETFSource"
            ) as lzp_source,
        ):
            register_private_sources(
                registry,
                pv_dir=pv_dir,
                lzp_dir=lzp_dir,
            )

        pv_source.assert_called_once_with(data_dir=pv_dir)
        lzp_source.assert_called_once_with(data_dir=lzp_dir)

    def test_none_preserves_default_directories(self):
        registry = {}

        register_private_sources(registry)

        assert registry["PV"]._data_dir == Path("data/custom/PV")
        assert registry["LZP"]._data_dir == Path("data/custom/LZP")
