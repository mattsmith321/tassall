"""Tests for as-of dated universe-file parsing and expansion."""

from datetime import date

import pytest

from tassall.model_store.model_store import ModelError
from tassall.model_store.universe_file import load_universe_file


def test_expands_annual_reentry_and_open_tail(tmp_path):
    path = tmp_path / "universe.csv"
    path.write_text(
        "# source\n1999-12-31,A,B\n2000-12-31,B,C\n2001-12-31,A,C\n",
        encoding="utf-8",
    )
    assert load_universe_file(path) == {
        "A": (
            (date(2000, 1, 1), date(2000, 12, 31)),
            (date(2002, 1, 1), None),
        ),
        "B": ((date(2000, 1, 1), date(2001, 12, 31)),),
        "C": ((date(2001, 1, 1), None),),
    }


def test_expands_quarterly_and_mixed_cadence(tmp_path):
    path = tmp_path / "universe.csv"
    path.write_text(
        "2020-03-31,A\n2020-06-30,A,B\n2021-02-15,B\n",
        encoding="utf-8",
    )
    assert load_universe_file(path) == {
        "A": ((date(2020, 4, 1), date(2021, 2, 15)),),
        "B": ((date(2020, 7, 1), None),),
    }


def test_single_row_is_open_ended_from_following_day(tmp_path):
    path = tmp_path / "universe.csv"
    path.write_text("2020-12-31,A,B\n", encoding="utf-8")

    assert load_universe_file(path) == {
        "A": ((date(2021, 1, 1), None),),
        "B": ((date(2021, 1, 1), None),),
    }


@pytest.mark.parametrize(
    "contents",
    [
        "",
        "2020,A\n",
        "2020-01-02,A\n2020-01-01,B\n",
        "2020-01-01,A\n2020-01-01,B\n",
        "2020-01-01,A,A\n",
        "2020-01-01,A,\n",
        "2020-01-01,YF|A\n",
        "not-a-date,A\n",
    ],
)
def test_rejects_invalid_files(tmp_path, contents):
    path = tmp_path / "universe.csv"
    path.write_text(contents, encoding="utf-8")
    with pytest.raises(ModelError):
        load_universe_file(path)


def test_rejects_missing_file(tmp_path):
    with pytest.raises(ModelError, match="not found"):
        load_universe_file(tmp_path / "missing.csv")
