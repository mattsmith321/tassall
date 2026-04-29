"""
tests/test_cli_sweep.py

Unit tests for tassall.cli sweep and set parsing functions.

Functions under test:
  _parse_glob        — curl-style glob token → list[int]
  _parse_sweep_arg   — "param=glob [glob ...]" → (param, groups)
  _expand_sweeps     — sweep args + base_overrides → list[RunSpec]
  _parse_set_arg     — "param=value" → (param, coerced_value)
  _coerce_value      — raw string → typed Python value for a Model field

All tests are pure unit tests — no network calls, no disk I/O, no Orchestrator.
"""

from __future__ import annotations

from datetime import date

import pytest

from tassall.presentation.cli import (
    _coerce_value,
    _expand_sweeps,
    _parse_glob,
    _parse_set_arg,
    _parse_sweep_arg,
)
from tassall.contracts import RunSpec


# ---------------------------------------------------------------------------
# _parse_glob
# ---------------------------------------------------------------------------

class TestParseGlob:

    def test_range_step_1(self):
        assert _parse_glob("[1-5]") == [1, 2, 3, 4, 5]

    def test_range_full_12(self):
        assert _parse_glob("[1-12]") == list(range(1, 13))

    def test_range_with_step_2(self):
        assert _parse_glob("[1-12:2]") == [1, 3, 5, 7, 9, 11]

    def test_range_with_step_3(self):
        assert _parse_glob("[1-12:3]") == [1, 4, 7, 10]

    def test_range_single_value(self):
        """[5-5] produces a single-element list."""
        assert _parse_glob("[5-5]") == [5]

    def test_explicit_list(self):
        assert _parse_glob("{1,3,6,12}") == [1, 3, 6, 12]

    def test_explicit_list_single(self):
        assert _parse_glob("{7}") == [7]

    def test_explicit_list_with_spaces(self):
        assert _parse_glob("{1, 3, 6}") == [1, 3, 6]

    def test_invalid_token_raises(self):
        with pytest.raises(ValueError, match="Unrecognised"):
            _parse_glob("1-12")

    def test_invalid_token_plain_int_raises(self):
        with pytest.raises(ValueError):
            _parse_glob("5")

    def test_whitespace_stripped(self):
        assert _parse_glob("  [1-3]  ") == [1, 2, 3]


# ---------------------------------------------------------------------------
# _parse_sweep_arg
# ---------------------------------------------------------------------------

class TestParseSweepArg:

    def test_single_group(self):
        param, groups = _parse_sweep_arg("lbp_lengths=[1-3]")
        assert param == "lbp_lengths"
        assert groups == [[1, 2, 3]]

    def test_two_groups(self):
        param, groups = _parse_sweep_arg("lbp_lengths=[1-3] [1-3]")
        assert param == "lbp_lengths"
        assert groups == [[1, 2, 3], [1, 2, 3]]

    def test_hyphen_normalised_to_underscore(self):
        param, groups = _parse_sweep_arg("lbp-lengths=[1-3]")
        assert param == "lbp_lengths"

    def test_explicit_list_group(self):
        param, groups = _parse_sweep_arg("lbp_lengths={1,3,6,12}")
        assert param == "lbp_lengths"
        assert groups == [[1, 3, 6, 12]]

    def test_mixed_groups(self):
        param, groups = _parse_sweep_arg("lbp_lengths=[1-3] {5,7}")
        assert groups == [[1, 2, 3], [5, 7]]

    def test_no_glob_tokens_raises(self):
        with pytest.raises(ValueError, match="No glob tokens"):
            _parse_sweep_arg("lbp_lengths=12")

    def test_step_group(self):
        param, groups = _parse_sweep_arg("lbp_lengths=[1-12:3]")
        assert groups == [[1, 4, 7, 10]]


# ---------------------------------------------------------------------------
# _expand_sweeps
# ---------------------------------------------------------------------------

class TestExpandSweeps:

    def test_no_sweep_no_base_returns_single_spec(self):
        specs = _expand_sweeps("TDM", [])
        assert len(specs) == 1
        assert specs[0].model_name == "TDM"
        assert specs[0].overrides == {}
        assert specs[0].variant == ""

    def test_no_sweep_with_base_overrides(self):
        base = {"start_date": date(1872, 1, 1)}
        specs = _expand_sweeps("TDM", [], base_overrides=base)
        assert len(specs) == 1
        assert specs[0].overrides["start_date"] == date(1872, 1, 1)
        assert specs[0].variant == ""

    def test_single_param_single_group(self):
        """lbp_lengths=[1-3] → 3 RunSpecs, each with a single-element list."""
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-3]"])
        assert len(specs) == 3
        assert specs[0].overrides == {"lbp_lengths": [1]}
        assert specs[1].overrides == {"lbp_lengths": [2]}
        assert specs[2].overrides == {"lbp_lengths": [3]}

    def test_single_param_variant_label_single_value(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-3]"])
        assert specs[0].variant == "lbp_lengths=1"
        assert specs[2].variant == "lbp_lengths=3"

    def test_single_param_two_groups_cartesian(self):
        """
        lbp_lengths=[1-2] [1-2] → 4 RunSpecs (Cartesian product):
        [1,1], [1,2], [2,1], [2,2]
        """
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-2] [1-2]"])
        assert len(specs) == 4
        values = [s.overrides["lbp_lengths"] for s in specs]
        assert [1, 1] in values
        assert [1, 2] in values
        assert [2, 1] in values
        assert [2, 2] in values

    def test_two_group_variant_label_is_list(self):
        """Multi-value list variant label uses list notation."""
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-2] [1-2]"])
        labels = [s.variant for s in specs]
        assert "lbp_lengths=[1, 1]" in labels
        assert "lbp_lengths=[2, 2]" in labels

    def test_two_params_cross_product(self):
        """Two --sweep args → Cartesian product across params."""
        specs = _expand_sweeps("TDM", [
            "lbp_lengths=[1-2]",
            "lbp_weights=[1-2]",
        ])
        assert len(specs) == 4
        combos = [(s.overrides["lbp_lengths"], s.overrides["lbp_weights"])
                  for s in specs]
        assert ([1], [1]) in combos
        assert ([1], [2]) in combos
        assert ([2], [1]) in combos
        assert ([2], [2]) in combos

    def test_two_params_variant_label_joined_with_semicolon(self):
        specs = _expand_sweeps("TDM", [
            "lbp_lengths=[1-2]",
            "lbp_weights=[1-2]",
        ])
        labels = [s.variant for s in specs]
        assert all(";" in label for label in labels)
        assert "lbp_lengths=1;lbp_weights=1" in labels

    def test_base_overrides_present_in_every_spec(self):
        """--set overrides appear in every RunSpec regardless of sweep."""
        base = {"start_date": date(1872, 1, 1), "start_balance": 50000.0}
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-3]"], base_overrides=base)
        assert len(specs) == 3
        for s in specs:
            assert s.overrides["start_date"] == date(1872, 1, 1)
            assert s.overrides["start_balance"] == 50000.0

    def test_sweep_overrides_win_over_base_on_conflict(self):
        """If --set and --sweep target the same param, sweep wins."""
        base = {"lbp_lengths": [99]}   # --set lbp_lengths=99
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-2]"], base_overrides=base)
        # Sweep should override the base value
        values = [s.overrides["lbp_lengths"] for s in specs]
        assert [1] in values
        assert [2] in values
        assert [99] not in values

    def test_all_specs_are_runspec_instances(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-5]"])
        assert all(isinstance(s, RunSpec) for s in specs)

    def test_model_name_preserved_in_all_specs(self):
        specs = _expand_sweeps("MY-MODEL", ["lbp_lengths=[1-3]"])
        assert all(s.model_name == "MY-MODEL" for s in specs)

    def test_twelve_sweep_values(self):
        """Full [1-12] sweep produces exactly 12 RunSpecs."""
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-12]"])
        assert len(specs) == 12


# ---------------------------------------------------------------------------
# _coerce_value
# ---------------------------------------------------------------------------

class TestCoerceValue:

    def test_date_field(self):
        val = _coerce_value("start_date", "1872-01-01")
        assert val == date(1872, 1, 1)

    def test_date_field_end(self):
        val = _coerce_value("end_date", "2026-03-31")
        assert val == date(2026, 3, 31)

    def test_date_pre_1900(self):
        """Dates before 1900 (e.g. LZP data) must parse correctly."""
        val = _coerce_value("start_date", "1794-01-01")
        assert val == date(1794, 1, 1)

    def test_float_field(self):
        val = _coerce_value("start_balance", "50000")
        assert val == 50000.0
        assert isinstance(val, float)

    def test_float_field_decimal(self):
        val = _coerce_value("start_balance", "10000.50")
        assert val == 10000.50

    def test_int_field(self):
        val = _coerce_value("num_assets", "2")
        assert val == 2
        assert isinstance(val, int)

    def test_str_field(self):
        val = _coerce_value("trading_frequency", "ME")
        assert val == "ME"

    def test_str_field_passthrough(self):
        val = _coerce_value("strategy", "XDM")
        assert val == "XDM"

    def test_list_int_field_single(self):
        val = _coerce_value("lbp_lengths", "12")
        assert val == [12]

    def test_list_int_field_multiple(self):
        val = _coerce_value("lbp_lengths", "3,6,12")
        assert val == [3, 6, 12]

    def test_list_int_field_with_spaces(self):
        val = _coerce_value("lbp_lengths", "3, 6, 12")
        assert val == [3, 6, 12]

    def test_lbp_weights_field(self):
        val = _coerce_value("lbp_weights", "50,50")
        assert val == [50, 50]

    def test_unknown_field_raises(self):
        with pytest.raises(ValueError, match="Unknown Model field"):
            _coerce_value("nonexistent_field", "anything")

    def test_invalid_date_format_raises(self):
        with pytest.raises(ValueError, match="date"):
            _coerce_value("start_date", "not-a-date")

    def test_invalid_float_raises(self):
        with pytest.raises(ValueError, match="float"):
            _coerce_value("start_balance", "not-a-number")

    def test_invalid_int_raises(self):
        with pytest.raises(ValueError, match="int"):
            _coerce_value("num_assets", "1.5")


# ---------------------------------------------------------------------------
# _parse_set_arg
# ---------------------------------------------------------------------------

class TestParseSetArg:

    def test_date_arg(self):
        param, val = _parse_set_arg("start_date=1872-01-01")
        assert param == "start_date"
        assert val == date(1872, 1, 1)

    def test_float_arg(self):
        param, val = _parse_set_arg("start_balance=50000")
        assert param == "start_balance"
        assert val == 50000.0

    def test_list_int_arg(self):
        param, val = _parse_set_arg("lbp_lengths=3,6,12")
        assert param == "lbp_lengths"
        assert val == [3, 6, 12]

    def test_hyphen_normalised_to_underscore(self):
        param, val = _parse_set_arg("start-date=1872-01-01")
        assert param == "start_date"
        assert val == date(1872, 1, 1)

    def test_missing_equals_raises(self):
        with pytest.raises(ValueError, match="Expected format"):
            _parse_set_arg("start_date1872-01-01")

    def test_unknown_field_raises(self):
        with pytest.raises(ValueError, match="Unknown Model field"):
            _parse_set_arg("bogus_field=123")

    def test_str_field(self):
        param, val = _parse_set_arg("trading_frequency=ME")
        assert param == "trading_frequency"
        assert val == "ME"