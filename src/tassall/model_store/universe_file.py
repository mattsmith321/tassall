"""Parse as-of dated universe membership files into validity windows."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from tassall.model_store.model_store import ModelError


def load_universe_file(path: Path) -> dict[str, tuple[tuple[date, date | None], ...]]:
    """Return per-ticker inclusive membership windows from an as-of CSV."""
    if not path.is_file():
        raise ModelError(f"Universe file not found: '{path}'")
    rows = _parse_rows(path)
    if not rows:
        raise ModelError(f"Universe file '{path}' contains no data rows")
    return _expand_rows(rows)


def _parse_rows(path: Path) -> list[tuple[date, list[str]]]:
    """Parse and validate ordered snapshot rows."""
    rows: list[tuple[date, list[str]]] = []
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), 1
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        as_of, tickers = _parse_row(path, line_number, line)
        if rows and as_of <= rows[-1][0]:
            raise ModelError(
                f"Universe file '{path}', line {line_number}: as-of dates must be "
                "strictly increasing"
            )
        rows.append((as_of, tickers))
    return rows


def _parse_row(path: Path, line_number: int, line: str) -> tuple[date, list[str]]:
    """Parse one non-comment universe row."""
    fields = [field.strip() for field in line.split(",")]
    if len(fields) < 2 or any(not field for field in fields):
        raise ModelError(
            f"Universe file '{path}', line {line_number}: expected "
            "AS_OF_DATE,TICKER[,TICKER...] with no empty fields"
        )
    as_of = _parse_as_of(path, line_number, fields[0])
    tickers = fields[1:]
    _validate_tickers(path, line_number, tickers)
    return as_of, tickers


def _parse_as_of(path: Path, line_number: int, value: str) -> date:
    """Parse one strict extended-format ISO date."""
    try:
        as_of = date.fromisoformat(value)
    except ValueError as exc:
        raise ModelError(
            f"Universe file '{path}', line {line_number}: invalid as-of date "
            f"'{value}' - expected YYYY-MM-DD"
        ) from exc
    if as_of.isoformat() != value:
        raise ModelError(
            f"Universe file '{path}', line {line_number}: invalid as-of date "
            f"'{value}' - expected YYYY-MM-DD"
        )
    return as_of


def _validate_tickers(path: Path, line_number: int, tickers: list[str]) -> None:
    """Validate one snapshot's bare, unique ticker list."""
    if any(any(marker in ticker for marker in "|:>") for ticker in tickers):
        raise ModelError(
            f"Universe file '{path}', line {line_number}: ticker tokens must "
            "be bare symbols without '|', ':', or '>'"
        )
    if len(set(tickers)) != len(tickers):
        raise ModelError(
            f"Universe file '{path}', line {line_number}: duplicate ticker"
        )


def _expand_rows(
    rows: list[tuple[date, list[str]]],
) -> dict[str, tuple[tuple[date, date | None], ...]]:
    """Expand ordered snapshots and merge adjacent ticker windows."""
    raw_windows: dict[str, list[tuple[date, date | None]]] = {}
    for index, (as_of, tickers) in enumerate(rows):
        end = rows[index + 1][0] if index + 1 < len(rows) else None
        start = as_of + timedelta(days=1)
        for ticker in tickers:
            windows = raw_windows.setdefault(ticker, [])
            _append_window(windows, start, end)
    return {ticker: tuple(windows) for ticker, windows in raw_windows.items()}


def _append_window(
    windows: list[tuple[date, date | None]], start: date, end: date | None
) -> None:
    """Merge one adjacent window or append a re-entry window."""
    if windows and windows[-1][1] is not None:
        previous_start, previous_end = windows[-1]
        assert previous_end is not None
        if previous_end + timedelta(days=1) == start:
            windows[-1] = (previous_start, end)
            return
    windows.append((start, end))
