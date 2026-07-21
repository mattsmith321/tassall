"""
_excel.py — shared Excel-reading helpers for the private file sources.

Portfolio Visualizer and LazyPortfolioETF export ``.xlsx`` workbooks that omit
the stylesheet's default style. When openpyxl (the engine pandas uses to read
them) loads such a file it emits::

    UserWarning: Workbook contains no default style, apply openpyxl's default

The warning is benign — openpyxl substitutes its own default and reads the data
correctly — but it is pure noise on every PV/LZP-backed run. Because we
knowingly ingest these foreign workbooks in the Source layer, we suppress that
one specific warning at the point of read via the context manager below.

Keep the filter narrow: match only this message and ``UserWarning`` so genuine
openpyxl problems still surface.
"""

from __future__ import annotations

import warnings
from contextlib import contextmanager
from collections.abc import Iterator

# Substring of the openpyxl message; ``warnings`` treats the ``message`` filter
# as a regex anchored at the start, so this matches the full warning text.
_DEFAULT_STYLE_MESSAGE = "Workbook contains no default style"


@contextmanager
def quiet_openpyxl_default_style() -> Iterator[None]:
    """Suppress openpyxl's benign "no default style" ``UserWarning``.

    Wrap any ``pd.read_excel`` / ``pd.ExcelFile`` call that reads a
    PortfolioVisualizer or LazyPortfolioETF export. Only that exact warning is
    filtered; all other warnings propagate unchanged.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=_DEFAULT_STYLE_MESSAGE,
            category=UserWarning,
        )
        yield
