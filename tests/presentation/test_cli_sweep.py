"""
tests/presentation/test_cli_sweep.py

Unit tests for tassall.presentation.cli parsing, resolution, and main().

Functions under test:
  _parse_glob        — curl-style glob token → list[int]
  _parse_sweep_arg   — "param=glob [glob ...]" → (param, groups)
  _expand_sweeps     — sweep args + base_overrides → list[RunSpec]
  _parse_set_arg     — "param=value" → (param, coerced_value)
  _coerce_value      — raw string → typed Python value for a Model field
  _unwrap_optional   — Optional/Union type normalization
  _file_label        — short source-file label
  main()             — target resolution, --dry-run, flag wiring, arg errors

Config-dir tests use tmp_path fixtures; no network calls, no real Orchestrator.
"""

from __future__ import annotations

import ast
import logging
import pickle
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Optional
from unittest.mock import MagicMock

import pytest

from tassall.contracts import RunSpec, TickerConfig, VerifyResult
from tassall.model_store.model_store import ModelError
from tassall.orchestrator import _apply_overrides
from tassall.presentation import cli as cli_module
from tassall.presentation.cli import (
    _coerce_value,
    _env_truthy,
    _expand_sweeps,
    _file_label,
    _parse_glob,
    _parse_set_arg,
    _parse_sweep_arg,
    _preflight_source,
    _resolve_log_level,
    _resolve_workers,
    _sweep_override_and_label,
    _unwrap_optional,
)
from tests.fixtures import TDM_TEST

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

    def test_weight_symbol_set(self):
        param, groups = _parse_sweep_arg("lbp_weights={BC,UC,FL,-FL}")
        assert param == "lbp_weights"
        assert groups == ["BC", "UC", "FL", "-FL"]

    def test_weight_symbol_set_is_case_insensitive(self):
        _, groups = _parse_sweep_arg("lbp_weights={eq,Ex,kw}")
        assert groups == ["EQ", "EX", "KW"]

    def test_reversed_weight_symbol_set(self):
        param, groups = _parse_sweep_arg("lbp_weights={EX,-EX}")
        assert param == "lbp_weights"
        assert groups == ["EX", "-EX"]

    def test_weight_symbol_integer_set_is_rejected(self):
        with pytest.raises(
            ValueError,
            match="weight sweep set must be all symbols or all integers",
        ):
            _parse_sweep_arg("lbp_weights={BC,50}")

    def test_unknown_weight_symbol_is_rejected(self):
        with pytest.raises(ValueError, match="unknown weight symbol"):
            _parse_sweep_arg("lbp_weights={EQ,ZZ}")

    def test_ev_marker_survives_parsing(self):
        param, groups = _parse_sweep_arg("lbp_weights=EV(25)")
        assert param == "lbp_weights"
        assert groups == [("__EV__", 25)]

    def test_reversed_ev_is_rejected(self):
        with pytest.raises(ValueError, match="EV cannot be reversed"):
            _parse_sweep_arg("lbp_weights=-EV(25)")

    def test_reversed_ev_in_symbol_set_is_unknown(self):
        with pytest.raises(ValueError, match=r"unknown weight symbol\(s\)"):
            _parse_sweep_arg("lbp_weights={-EV(25)}")

    @pytest.mark.parametrize(
        "param",
        [
            "possession_lbp_weights",
            "offensive_lbp_weights",
            "defensive_lbp_weights",
        ],
    )
    def test_per_universe_ev_is_rejected(self, param):
        with pytest.raises(ValueError, match="EV is supported only for lbp_weights"):
            _parse_sweep_arg(f"{param}=EV(25)")

    @pytest.mark.parametrize(
        "param",
        [
            "possession_lbp_weights",
            "offensive_lbp_weights",
            "defensive_lbp_weights",
        ],
    )
    def test_per_universe_reversed_ev_is_rejected(self, param):
        with pytest.raises(ValueError, match="EV cannot be reversed"):
            _parse_sweep_arg(f"{param}=-EV(25)")

    def test_per_universe_symbol_set_is_supported(self):
        param, groups = _parse_sweep_arg("possession_lbp_weights={EQ,EX}")
        assert param == "possession_lbp_weights"
        assert groups == ["EQ", "EX"]

    def test_negative_weight_sweep_set_stays_numeric(self):
        param, groups = _parse_sweep_arg("lbp_weights={-5,10}")
        assert param == "lbp_weights"
        assert groups == [[-5, 10]]

    def test_source_brace_set(self):
        assert _parse_sweep_arg("source={TIINGO,PV}") == (
            "source",
            ["TIINGO", "PV"],
        )

    @pytest.mark.parametrize(
        "arg",
        [
            "source={}",
            "source={PV,}",
            "source={PV,,YF}",
            "source={PV",
            "source=PV}",
            "source=TIINGO PV",
            "source=TIINGO,PV",
        ],
    )
    def test_source_requires_well_formed_brace_set(self, arg):
        with pytest.raises(ValueError):
            _parse_sweep_arg(arg)

    def test_source_sweep_value_stays_scalar(self):
        assert _sweep_override_and_label("source", "PV") == ("PV", "source=PV")

    def test_possession_mode_brace_set_is_canonical(self):
        assert _parse_sweep_arg("possession_mode={absolute,Breadth}") == (
            "possession_mode",
            ["ABSOLUTE", "BREADTH"],
        )

    @pytest.mark.parametrize(
        "param",
        ["lbp_weighting", "possession_lbp_weighting"],
    )
    def test_lbp_weighting_brace_set_is_canonical(self, param):
        assert _parse_sweep_arg(f"{param}={{perf,Rank}}") == (
            param,
            ["PERF", "RANK"],
        )

    def test_source_brace_set_error_shows_concrete_example(self):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg("source=PV")
        assert "source={TIINGO,PV}" in str(exc_info.value)

    def test_possession_mode_brace_set_error_shows_concrete_example(self):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg("possession_mode=BREADTH")
        assert "possession_mode={ABSOLUTE,BREADTH}" in str(exc_info.value)

    def test_possession_mode_requires_brace_set(self):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg("possession_mode=BREADTH")
        message = str(exc_info.value)
        assert "possession_mode" in message
        assert "Use --set" in message

    def test_lbp_weighting_requires_brace_set_with_concrete_example(self):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg("lbp_weighting=PERF")
        message = str(exc_info.value)
        assert "lbp_weighting={PERF,RANK}" in message
        assert "Use --set" in message

    def test_empty_lbp_weighting_set_names_field(self):
        with pytest.raises(ValueError, match="lbp_weighting"):
            _parse_sweep_arg("lbp_weighting={}")

    @pytest.mark.parametrize(
        "arg",
        [
            "possession_mode={}",
            "possession_mode={ABSOLUTE,}",
            "possession_mode={ABSOLUTE,,BREADTH}",
        ],
    )
    def test_malformed_possession_mode_set_names_field(self, arg):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg(arg)
        message = str(exc_info.value)
        assert "possession_mode" in message
        assert "source set" not in message


# ---------------------------------------------------------------------------
# _expand_sweeps
# ---------------------------------------------------------------------------


class TestExpandSweeps:
    def test_expanded_specs_are_picklable(self):
        specs = _expand_sweeps(
            "TDM",
            ["lbp_lengths=[1-2]", "source={CSV,PV}"],
            base_overrides={"start_date": date(2020, 1, 1)},
        )

        assert pickle.loads(pickle.dumps(specs)) == specs

    def test_no_sweep_no_base_returns_single_spec(self):
        specs = _expand_sweeps("TDM", [])
        assert len(specs) == 1
        assert specs[0].target_model == "TDM"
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
        specs = _expand_sweeps(
            "TDM",
            [
                "lbp_lengths=[1-2]",
                "lbp_weights=[1-2]",
            ],
        )
        assert len(specs) == 4
        combos = [
            (s.overrides["lbp_lengths"], s.overrides["lbp_weights"]) for s in specs
        ]
        assert ([1], [1]) in combos
        assert ([1], [2]) in combos
        assert ([2], [1]) in combos
        assert ([2], [2]) in combos

    def test_two_params_variant_label_joined_with_semicolon(self):
        specs = _expand_sweeps(
            "TDM",
            [
                "lbp_lengths=[1-2]",
                "lbp_weights=[1-2]",
            ],
        )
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
        base = {"lbp_lengths": [99]}  # --set lbp_lengths=99
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-2]"], base_overrides=base)
        # Sweep should override the base value
        values = [s.overrides["lbp_lengths"] for s in specs]
        assert [1] in values
        assert [2] in values
        assert [99] not in values

    def test_all_specs_are_runspec_instances(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-5]"])
        assert all(isinstance(s, RunSpec) for s in specs)

    def test_target_model_preserved_in_all_specs(self):
        specs = _expand_sweeps("MY-MODEL", ["lbp_lengths=[1-3]"])
        assert all(s.target_model == "MY-MODEL" for s in specs)

    def test_twelve_sweep_values(self):
        """Full [1-12] sweep produces exactly 12 RunSpecs."""
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-12]"])
        assert len(specs) == 12

    def test_weight_symbol_set_builds_bare_string_overrides(self):
        specs = _expand_sweeps("TDM", ["lbp_weights={BC,UC,FL,-FL}"])
        assert [spec.overrides["lbp_weights"] for spec in specs] == [
            "BC",
            "UC",
            "FL",
            "-FL",
        ]
        assert [spec.variant for spec in specs] == [
            "lbp_weights=BC",
            "lbp_weights=UC",
            "lbp_weights=FL",
            "lbp_weights=-FL",
        ]

    def test_reversed_weight_symbol_set_builds_labels(self):
        specs = _expand_sweeps("TDM", ["lbp_weights={EX,-EX}"])

        assert [spec.overrides["lbp_weights"] for spec in specs] == ["EX", "-EX"]
        assert [spec.variant for spec in specs] == [
            "lbp_weights=EX",
            "lbp_weights=-EX",
        ]

    def test_source_set_builds_scalar_overrides_and_labels(self):
        specs = _expand_sweeps("TDM", ["source={TIINGO,PV}"])

        assert [spec.overrides["source"] for spec in specs] == ["TIINGO", "PV"]
        assert [spec.variant for spec in specs] == [
            "source=TIINGO",
            "source=PV",
        ]

    def test_possession_threshold_sweep_stores_scalars(self):
        specs = _expand_sweeps(
            "TDM",
            ["possession_breadth_threshold={1,2}"],
        )

        values = [spec.overrides["possession_breadth_threshold"] for spec in specs]
        assert values == [1, 2]
        assert all(type(value) is int for value in values)
        assert [spec.variant for spec in specs] == [
            "possession_breadth_threshold=1",
            "possession_breadth_threshold=2",
        ]

    def test_possession_threshold_multi_glob_is_rejected(self):
        with pytest.raises(ValueError, match="possession_breadth_threshold"):
            _expand_sweeps(
                "TDM",
                ["possession_breadth_threshold=[1-2] [1-2]"],
            )

    def test_possession_mode_sweep_stores_canonical_scalars_and_labels(self):
        specs = _expand_sweeps(
            "TDM",
            ["possession_mode={absolute,breadth}"],
        )

        assert [spec.overrides["possession_mode"] for spec in specs] == [
            "ABSOLUTE",
            "BREADTH",
        ]
        assert [spec.variant for spec in specs] == [
            "possession_mode=ABSOLUTE",
            "possession_mode=BREADTH",
        ]

    @pytest.mark.parametrize(
        "param",
        ["lbp_weighting", "possession_lbp_weighting"],
    )
    def test_lbp_weighting_sweep_stores_canonical_scalars_and_labels(self, param):
        specs = _expand_sweeps("TDM", [f"{param}={{perf,rank}}"])

        assert [spec.overrides[param] for spec in specs] == ["PERF", "RANK"]
        assert [spec.variant for spec in specs] == [
            f"{param}=PERF",
            f"{param}=RANK",
        ]

    def test_source_crosses_with_numeric_sweep(self):
        specs = _expand_sweeps(
            "TDM",
            ["source={TIINGO,PV}", "lbp_lengths=[6-12:6]"],
        )

        assert len(specs) == 4
        assert {
            (spec.overrides["source"], tuple(spec.overrides["lbp_lengths"]))
            for spec in specs
        } == {
            ("TIINGO", (6,)),
            ("TIINGO", (12,)),
            ("PV", (6,)),
            ("PV", (12,)),
        }

    def test_source_crosses_with_ev(self):
        specs = _expand_sweeps(
            "TDM",
            ["source={TIINGO,PV}", "lbp_weights=EV(25)"],
            lbp_length_count=2,
        )

        assert len(specs) == 6
        assert {spec.overrides["source"] for spec in specs} == {"TIINGO", "PV"}
        assert all(isinstance(spec.overrides["source"], str) for spec in specs)

    def test_ev_expands_before_cartesian_product(self):
        specs = _expand_sweeps(
            "TDM",
            ["lbp_weights=EV(25)"],
            lbp_length_count=2,
        )
        assert [spec.overrides["lbp_weights"] for spec in specs] == [
            [25, 75],
            [50, 50],
            [75, 25],
        ]
        assert all("__EV__" not in spec.variant for spec in specs)

    def test_ev_bad_step_raises(self):
        with pytest.raises(
            ValueError,
            match="EV step must be one of 5, 10, 20, 25",
        ):
            _expand_sweeps(
                "TDM",
                ["lbp_weights=EV(15)"],
                lbp_length_count=2,
            )

    @pytest.mark.parametrize(
        "sweeps",
        [
            ["lbp_weights={EQ,EX}", "lbp_weights={LL,LS}"],
            ["lbp_weights={EQ,EX}", "lbp_weights=EV(25)"],
            ["lbp_weights=EV(25)", "lbp_weights={EQ,EX}"],
        ],
    )
    def test_duplicate_weight_alias_is_rejected(self, sweeps):
        with pytest.raises(ValueError, match="at most one --sweep"):
            _expand_sweeps("TDM", sweeps, lbp_length_count=2)


# ---------------------------------------------------------------------------
# _unwrap_optional
# ---------------------------------------------------------------------------


class TestUnwrapOptional:
    def test_typing_optional_int(self):
        assert _unwrap_optional(Optional[int]) == (int, None, ())

    def test_pep_604_optional_int(self):
        assert _unwrap_optional(int | None) == (int, None, ())

    def test_plain_int_passthrough(self):
        assert _unwrap_optional(int) == (int, None, ())

    def test_pep_604_optional_str(self):
        assert _unwrap_optional(str | None) == (str, None, ())

    def test_list_preserves_origin_and_args(self):
        assert _unwrap_optional(list[int]) == (list[int], list, (int,))

    def test_optional_list_rederives_origin_and_args(self):
        assert _unwrap_optional(Optional[list[int]]) == (list[int], list, (int,))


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

    def test_taa_threshold_override_is_int(self):
        val = _coerce_value("possession_breadth_threshold", "2")
        assert val == 2
        assert isinstance(val, int)

    def test_taa_mode_override_stays_raw_string(self):
        assert _coerce_value("possession_mode", "breadth") == "breadth"

    @pytest.mark.parametrize(
        ("param", "raw"),
        [
            ("lbp_weighting", "RANK"),
            ("lbp_weighting", "rank"),
            ("possession_lbp_weighting", "RANK"),
        ],
    )
    def test_lbp_weighting_override_stays_scalar_string(self, param, raw):
        assert _coerce_value(param, raw) == raw

    def test_invalid_taa_threshold_raises(self):
        with pytest.raises(ValueError):
            _coerce_value("possession_breadth_threshold", "x")

    def test_list_str_field_single(self):
        val = _coerce_value("indicators", "LBP")
        assert val == ["LBP"]

    def test_list_str_field_multiple(self):
        val = _coerce_value("indicators", "LBP,DD")
        assert val == ["LBP", "DD"]

    def test_list_str_field_with_spaces(self):
        val = _coerce_value("indicators", "LBP, DD")
        assert val == ["LBP", "DD"]

    def test_list_str_field_two_items(self):
        val = _coerce_value("indicators", "LBP,DD")
        assert val == ["LBP", "DD"]

    def test_unknown_field_raises(self):
        with pytest.raises(ValueError, match="Unknown Model field"):
            _coerce_value("nonexistent_field", "anything")

    def test_universe_file_is_not_a_cli_override_field(self):
        with pytest.raises(ValueError, match="Unknown Model field"):
            _coerce_value("universe_file", "universe.csv")

    def test_invalid_date_format_raises(self):
        with pytest.raises(ValueError, match="date"):
            _coerce_value("start_date", "not-a-date")

    def test_invalid_float_raises(self):
        with pytest.raises(ValueError, match="float"):
            _coerce_value("start_balance", "not-a-number")

    def test_invalid_int_raises(self):
        with pytest.raises(ValueError, match="int"):
            _coerce_value("num_assets", "1.5")

    @pytest.mark.parametrize(
        ("param", "raw", "expected"),
        [
            ("lbp_lengths", "3,6,12", [3, 6, 12]),
            ("lbp_units", "M,M,M", ["M", "M", "M"]),
            ("lbp_weights", "63,21,11,5", [63, 21, 11, 5]),
            ("possession_lbp_lengths", "6", [6]),
        ],
    )
    def test_lbp_override_alias(self, param, raw, expected):
        assert _coerce_value(param, raw) == expected

    @pytest.mark.parametrize("raw", ["3 6 12", "3, 6 ,12"])
    def test_lbp_override_mixed_separators(self, raw):
        assert _coerce_value("lbp_lengths", raw) == [3, 6, 12]

    @pytest.mark.parametrize(
        ("param", "raw", "expected"),
        [
            ("lbp_weights", "EQ", "EQ"),
            ("lbp_weights", "BC", "BC"),
            ("lbp_weights", "UC", "UC"),
            ("lbp_weights", "-FL", "-FL"),
            ("lbp_weights", "-KW", "-KW"),
            ("lbp_weights", "-eq", "-eq"),
            ("possession_lbp_weights", "eq", "eq"),
            ("offensive_lbp_weights", "Kw", "Kw"),
            ("defensive_lbp_weights", "LS", "LS"),
        ],
    )
    def test_lbp_weight_symbol_passes_through(self, param, raw, expected):
        assert _coerce_value(param, raw) == expected

    def test_multiple_lbp_weight_symbols_raise(self):
        with pytest.raises(
            ValueError,
            match="a weight symbol must be a single value",
        ):
            _coerce_value("lbp_weights", "EQ,EX")

    def test_negative_lbp_weights_stay_numeric(self):
        assert _coerce_value("lbp_weights", "-5,105") == [-5, 105]

    @pytest.mark.parametrize("raw", ["", "  ", ","])
    def test_empty_lbp_override_raises(self, raw):
        with pytest.raises(ValueError, match="empty list"):
            _coerce_value("lbp_lengths", raw)

    def test_empty_lbp_weighting_override_raises(self):
        with pytest.raises(ValueError, match="empty list"):
            _coerce_value("lbp_weighting", "")

    @pytest.mark.parametrize("raw", ["PERF,RANK", "PERF RANK"])
    def test_multiple_lbp_weighting_values_raise(self, raw):
        with pytest.raises(ValueError, match="requires a single value"):
            _coerce_value("lbp_weighting", raw)

    def test_unknown_field_lists_lbp_aliases(self):
        with pytest.raises(ValueError) as exc_info:
            _coerce_value("lpb_lengths", "6")
        assert "lbp_lengths" in str(exc_info.value)

    def test_unknown_field_lists_taa_aliases(self):
        with pytest.raises(ValueError) as exc_info:
            _coerce_value("posession_mode", "BREADTH")
        message = str(exc_info.value)
        assert "possession_mode" in message
        assert "possession_breadth_threshold" in message


# ---------------------------------------------------------------------------
# _parse_set_arg
# ---------------------------------------------------------------------------


class TestParseSetArg:
    def test_display_family_parses_as_text(self):
        assert _parse_set_arg("family=Core") == ("family", "Core")

    def test_date_arg(self):
        param, val = _parse_set_arg("start_date=1872-01-01")
        assert param == "start_date"
        assert val == date(1872, 1, 1)

    def test_float_arg(self):
        param, val = _parse_set_arg("start_balance=50000")
        assert param == "start_balance"
        assert val == 50000.0

    def test_list_str_arg(self):
        param, val = _parse_set_arg("indicators=LBP,DD")
        assert param == "indicators"
        assert val == ["LBP", "DD"]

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


# ---------------------------------------------------------------------------
# _coerce_value — ticker fields
# ---------------------------------------------------------------------------


class TestCoerceValueTickerFields:
    def test_single_ticker_returns_str_list(self):
        """list[TickerConfig] fields return list[str] at coerce time."""
        val = _coerce_value("offensive_tickers", "VBMFX")
        assert val == ["VBMFX"]
        assert isinstance(val[0], str)

    def test_multiple_tickers_comma_separated(self):
        val = _coerce_value("offensive_tickers", "VFINX,VGTSX")
        assert val == ["VFINX", "VGTSX"]

    def test_multiple_tickers_space_separated(self):
        val = _coerce_value("offensive_tickers", "VFINX VGTSX")
        assert val == ["VFINX", "VGTSX"]

    def test_defensive_tickers_field(self):
        val = _coerce_value("defensive_tickers", "IEF")
        assert val == ["IEF"]

    def test_possession_tickers_field(self):
        val = _coerce_value("possession_tickers", "BIL")
        assert val == ["BIL"]

    def test_traded_tickers_field(self):
        val = _coerce_value("tickers", "SPY EFA")
        assert val == ["SPY", "EFA"]

    def test_single_tickerconfig_field_returns_str(self):
        """Single TickerConfig fields return str at coerce time."""
        val = _coerce_value("risk_free_ticker", "RISKFREE")
        assert val == "RISKFREE"
        assert isinstance(val, str)

    def test_benchmark_ticker_returns_str(self):
        val = _coerce_value("benchmark_ticker", "SPY")
        assert val == "SPY"
        assert isinstance(val, str)

    def test_inflation_ticker_explicit_source_returns_str(self):
        val = _coerce_value("inflation_ticker", "CSV|CPI")
        assert val == "CSV|CPI"
        assert isinstance(val, str)

    def test_numeric_fields_unaffected(self):
        assert _coerce_value("indicators", "LBP,DD") == ["LBP", "DD"]
        assert _coerce_value("num_assets", "2") == 2
        assert _coerce_value("start_balance", "10000") == 10000.0


# ---------------------------------------------------------------------------
# _coerce_value — Optional/Union fields and _file_label
# ---------------------------------------------------------------------------


class TestCoerceValueOptionalFields:
    def test_optional_str_field_unwraps_union(self):
        """`link: str | None` — the Union normalization branch must unwrap
        to str and pass the value through."""
        val = _coerce_value("link", "https://example.com/model")
        assert val == "https://example.com/model"
        assert isinstance(val, str)


class TestFileLabel:
    def test_plain_config_file_uses_bare_name(self):
        assert _file_label(Path("configs/assets.ini")) == "assets.ini"


# ---------------------------------------------------------------------------
# Ticker sweep — _expand_sweeps with ticker list fields
# ---------------------------------------------------------------------------


class TestTickerBraceSweep:
    def test_multi_ticker_variants(self):
        specs = _expand_sweeps("TDM", ["offensive_tickers={SPY VEU, SPY VXUS}"])
        assert [spec.overrides["offensive_tickers"] for spec in specs] == [
            ["SPY", "VEU"],
            ["SPY", "VXUS"],
        ]

    def test_three_single_ticker_list_variants(self):
        specs = _expand_sweeps("ASSET-PV", ["offensive_tickers={SPY, VEU, VTI}"])
        assert [spec.overrides["offensive_tickers"] for spec in specs] == [
            ["SPY"],
            ["VEU"],
            ["VTI"],
        ]

    def test_multi_ticker_variant_label(self):
        specs = _expand_sweeps("TDM", ["offensive_tickers={SPY VEU}"])
        assert specs[0].variant == "offensive_tickers=SPY+VEU"

    def test_target_model_and_base_overrides_are_preserved(self):
        specs = _expand_sweeps(
            "ASSET-PV",
            ["offensive_tickers={SPY,VEU}"],
            base_overrides={"start_balance": 50_000.0},
        )
        assert all(spec.target_model == "ASSET-PV" for spec in specs)
        assert all(spec.overrides["start_balance"] == 50_000.0 for spec in specs)

    def test_cross_product_with_numeric_sweep(self):
        specs = _expand_sweeps(
            "TDM",
            [
                "offensive_tickers={SPY VEU,SPY VXUS}",
                "lbp_lengths=[6-12:6]",
            ],
        )
        assert len(specs) == 4
        assert {tuple(spec.overrides["offensive_tickers"]) for spec in specs} == {
            ("SPY", "VEU"),
            ("SPY", "VXUS"),
        }
        assert {tuple(spec.overrides["lbp_lengths"]) for spec in specs} == {
            (6,),
            (12,),
        }

    @pytest.mark.parametrize("param", ["tickers", "defensive_tickers"])
    def test_other_ticker_list_fields_use_brace_variants(self, param):
        specs = _expand_sweeps("TDM", [f"{param}={{SPY VEU,EFA}}"])
        assert [spec.overrides[param] for spec in specs] == [
            ["SPY", "VEU"],
            ["EFA"],
        ]

    @pytest.mark.parametrize("raw", ["{}", "{ }", "{,}"])
    def test_set_requires_non_blank_element(self, raw):
        with pytest.raises(ValueError, match="at least one non-blank"):
            _parse_sweep_arg(f"possession_tickers={raw}")


class TestTickerSingleFieldBrace:
    def test_inflation_ticker_preserves_explicit_sources(self):
        specs = _expand_sweeps("TDM", ["inflation_ticker={CSV|CPI,CSV|ALT_CPI}"])
        assert [spec.overrides["inflation_ticker"] for spec in specs] == [
            "CSV|CPI",
            "CSV|ALT_CPI",
        ]

    def test_bare_single_ticker_is_rejected(self):
        with pytest.raises(ValueError, match="brace set"):
            _parse_sweep_arg("inflation_ticker=CPI")

    def test_multi_token_single_ticker_element_is_rejected(self):
        with pytest.raises(ValueError, match="exactly one ticker"):
            _parse_sweep_arg("benchmark_ticker={SPY VEU}")

    def test_blank_single_ticker_element_is_rejected(self):
        with pytest.raises(ValueError, match="exactly one ticker"):
            _parse_sweep_arg("risk_free_ticker={CASH,}")


class TestTickerBlank:
    def test_trailing_blank_variant(self):
        specs = _expand_sweeps("TDM", ["possession_tickers={SPY,}"])
        assert [spec.overrides["possession_tickers"] for spec in specs] == [
            ["SPY"],
            [],
        ]
        assert specs[1].variant == "possession_tickers=none"

    def test_leading_blank_variant(self):
        specs = _expand_sweeps("TDM", ["possession_tickers={,SPY}"])
        assert [spec.overrides["possession_tickers"] for spec in specs] == [
            [],
            ["SPY"],
        ]

    @pytest.mark.parametrize(
        "param", ["tickers", "offensive_tickers", "defensive_tickers"]
    )
    def test_blank_rejected_for_non_possession_list_fields(self, param):
        with pytest.raises(ValueError, match="only for possession_tickers"):
            _parse_sweep_arg(f"{param}={{SPY,}}")

    def test_empty_override_passes_through_to_model(self):
        model = replace(
            TDM_TEST,
            possession_tickers=[TickerConfig(ticker="SPY", source="YF")],
        )
        store = MagicMock()
        store._today = date(2026, 8, 20)

        result = _apply_overrides(model, {"possession_tickers": []}, store)

        assert result.possession_tickers == []
        store._parse_ticker.assert_not_called()

    def test_blank_sweep_variant_reaches_model_as_empty_list(self):
        specs = _expand_sweeps("TDM", ["possession_tickers={SPY,}"])
        model = replace(
            TDM_TEST,
            possession_tickers=[TickerConfig(ticker="ORIGINAL", source="YF")],
        )
        store = MagicMock()
        store._today = date(2026, 8, 20)
        store._parse_ticker.side_effect = lambda token, default_source: TickerConfig(
            ticker=token, source=default_source
        )

        models = [_apply_overrides(model, spec.overrides, store) for spec in specs]

        assert [[tc.ticker for tc in item.possession_tickers] for item in models] == [
            ["SPY"],
            [],
        ]


class TestTickerEvPowerset:
    def test_three_ticker_pool_has_exact_ordered_powerset(self):
        specs = _expand_sweeps("TDM", ["offensive_tickers=EV(SPY VEU VTI)"])
        assert [spec.overrides["offensive_tickers"] for spec in specs] == [
            ["SPY"],
            ["VEU"],
            ["VTI"],
            ["SPY", "VEU"],
            ["SPY", "VTI"],
            ["VEU", "VTI"],
            ["SPY", "VEU", "VTI"],
        ]

    def test_two_ticker_pool_has_three_variants(self):
        specs = _expand_sweeps("TDM", ["offensive_tickers=EV(A B)"])
        assert [spec.overrides["offensive_tickers"] for spec in specs] == [
            ["A"],
            ["B"],
            ["A", "B"],
        ]

    def test_pool_is_deduped_in_input_order(self):
        specs = _expand_sweeps("TDM", ["offensive_tickers=EV(SPY SPY VEU)"])
        assert [spec.overrides["offensive_tickers"] for spec in specs] == [
            ["SPY"],
            ["VEU"],
            ["SPY", "VEU"],
        ]

    @pytest.mark.parametrize("raw", ["EV()", "EV( )"])
    def test_empty_pool_is_rejected(self, raw):
        with pytest.raises(ValueError, match="EV pool is empty"):
            _parse_sweep_arg(f"offensive_tickers={raw}")

    def test_comma_separated_pool_is_rejected(self):
        with pytest.raises(ValueError, match="space-separated"):
            _parse_sweep_arg("offensive_tickers=EV(SPY,VEU)")

    def test_reversed_ev_is_rejected(self):
        with pytest.raises(ValueError, match="EV cannot be reversed"):
            _parse_sweep_arg("offensive_tickers=-EV(SPY VEU)")

    def test_ev_is_rejected_for_single_ticker_field(self):
        with pytest.raises(ValueError, match="not valid for a single-ticker field"):
            _parse_sweep_arg("risk_free_ticker=EV(SPY VEU)")

    def test_cross_product_with_lbp_lengths_skips_weight_ev_guard(self):
        args = ["offensive_tickers=EV(SPY VEU)", "lbp_lengths=[6-12:6]"]
        parsed = [_parse_sweep_arg(arg) for arg in args]
        store = MagicMock()

        assert (
            cli_module._lbp_length_count_for_ev(
                parsed, {}, store, Path("unused.ini"), "TDM"
            )
            is None
        )
        store.load_section.assert_not_called()
        assert len(_expand_sweeps("TDM", args)) == 6


class TestLbpLengthsEv:
    def test_two_equal_pools_have_exact_combinations(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=EV([1-3] [1-3])"])

        assert [spec.overrides["lbp_lengths"] for spec in specs] == [
            [1, 2],
            [1, 3],
            [2, 3],
        ]

    def test_twelve_value_pair_pool_has_66_unique_sorted_combinations(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=EV([1-12] [1-12])"])
        overrides = [spec.overrides["lbp_lengths"] for spec in specs]

        assert len(overrides) == 66
        assert overrides[0] == [1, 2]
        assert overrides[-1] == [11, 12]
        assert overrides == sorted(overrides)
        assert all(
            all(left < right for left, right in zip(value, value[1:]))
            for value in overrides
        )
        assert len(overrides) == len({tuple(value) for value in overrides})

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("EV([1-2] [2-3])", [[1, 2], [1, 3], [2, 3]]),
            ("EV([1-6:2] [1-6:2])", [[1, 3], [1, 5], [3, 5]]),
            (
                "EV({1,3,6,12} {1,3,6,12})",
                [[1, 3], [1, 6], [1, 12], [3, 6], [3, 12], [6, 12]],
            ),
            ("EV({3,1,2} {3,1,2})", [[1, 2], [1, 3], [2, 3]]),
            ("EV({1,1,2} {1,1,2})", [[1, 2]]),
        ],
    )
    def test_pool_forms_and_ordering(self, raw, expected):
        specs = _expand_sweeps("TDM", [f"lbp_lengths={raw}"])

        assert [spec.overrides["lbp_lengths"] for spec in specs] == expected

    def test_single_group_has_singleton_overrides_and_labels(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=EV([1-3])"])

        assert [spec.overrides["lbp_lengths"] for spec in specs] == [
            [1],
            [2],
            [3],
        ]
        assert [spec.variant for spec in specs] == [
            "lbp_lengths=1",
            "lbp_lengths=2",
            "lbp_lengths=3",
        ]

    def test_three_groups_have_four_combinations(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=EV([1-4] [1-4] [1-4])"])
        overrides = [spec.overrides["lbp_lengths"] for spec in specs]

        assert overrides == [[1, 2, 3], [1, 2, 4], [1, 3, 4], [2, 3, 4]]
        assert all(
            all(left < right for left, right in zip(value, value[1:]))
            for value in overrides
        )

    def test_two_slot_variant_label_uses_list_notation(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=EV([1-2] [1-2])"])

        assert specs[0].variant == "lbp_lengths=[1, 2]"

    def test_cross_product_with_source(self):
        specs = _expand_sweeps(
            "TDM",
            ["lbp_lengths=EV([1-3] [1-3])", "source={TIINGO,PV}"],
        )

        assert len(specs) == 6
        assert {
            (tuple(spec.overrides["lbp_lengths"]), spec.overrides["source"])
            for spec in specs
        } == {
            ((1, 2), "TIINGO"),
            ((1, 2), "PV"),
            ((1, 3), "TIINGO"),
            ((1, 3), "PV"),
            ((2, 3), "TIINGO"),
            ((2, 3), "PV"),
        }

    @pytest.mark.parametrize(
        "raw",
        ["EV([1-1] [1-1])", "EV([5-5] [3-3])"],
    )
    def test_empty_filtered_result_is_rejected(self, raw):
        arg = f"lbp_lengths={raw}"
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg(arg)

        message = str(exc_info.value)
        assert "no strictly-increasing" in message
        assert arg in message

    @pytest.mark.parametrize("raw", ["EV()", "EV( )"])
    def test_empty_pool_is_rejected(self, raw):
        with pytest.raises(ValueError, match="EV length pool is empty"):
            _parse_sweep_arg(f"lbp_lengths={raw}")

    def test_residual_junk_is_rejected(self):
        with pytest.raises(ValueError, match="Unrecognised text"):
            _parse_sweep_arg("lbp_lengths=EV([1-3] foo)")

    def test_comma_separated_groups_are_rejected(self):
        with pytest.raises(ValueError, match="space-separated"):
            _parse_sweep_arg("lbp_lengths=EV([1-3],[1-3])")

    def test_adjacent_groups_are_rejected(self):
        with pytest.raises(ValueError, match="whitespace-separated"):
            _parse_sweep_arg("lbp_lengths=EV([1-3][1-3])")

    def test_inner_padding_is_accepted(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=EV( [1-3]   [1-3] )"])

        assert [spec.overrides["lbp_lengths"] for spec in specs] == [
            [1, 2],
            [1, 3],
            [2, 3],
        ]

    @pytest.mark.parametrize("raw", ["EV ([1-3])", "--EV([1-3])"])
    def test_noncanonical_ev_like_wrapper_is_rejected(self, raw):
        with pytest.raises(ValueError, match=r"Malformed EV\(\.\.\.\) argument"):
            _parse_sweep_arg(f"lbp_lengths={raw}")

    def test_nonempty_body_without_glob_is_rejected(self):
        with pytest.raises(ValueError, match="Unrecognised text"):
            _parse_sweep_arg("lbp_lengths=EV(foo)")

    @pytest.mark.parametrize("raw", ["EV([1-3])junk", "EV([1-3]"])
    def test_malformed_outer_wrapper_is_rejected(self, raw):
        with pytest.raises(ValueError, match=r"Malformed EV\(\.\.\.\) argument"):
            _parse_sweep_arg(f"lbp_lengths={raw}")

    def test_malformed_matched_glob_is_rejected(self):
        with pytest.raises(ValueError, match="Unrecognised sweep glob token"):
            _parse_sweep_arg("lbp_lengths=EV([1-x] [1-3])")

    def test_reversed_ev_is_rejected(self):
        with pytest.raises(ValueError, match="EV cannot be reversed"):
            _parse_sweep_arg("lbp_lengths=-EV([1-3] [1-3])")

    @pytest.mark.parametrize(
        "param",
        [
            "possession_lbp_lengths",
            "offensive_lbp_lengths",
            "defensive_lbp_lengths",
            "num_assets",
        ],
    )
    def test_length_ev_is_rejected_for_other_numeric_fields(self, param):
        with pytest.raises(ValueError, match="supported only for lbp_lengths"):
            _parse_sweep_arg(f"{param}=EV([1-3] [1-3])")

    def test_length_only_ev_skips_weight_ev_preflight(self):
        parsed = [_parse_sweep_arg("lbp_lengths=EV([1-3] [1-3])")]
        store = MagicMock()

        assert (
            cli_module._lbp_length_count_for_ev(
                parsed, {}, store, Path("unused.ini"), "TDM"
            )
            is None
        )
        store.load_section.assert_not_called()


class TestLbpLengthsSet:
    def test_expands_explicit_tuples_in_order_with_labels(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths={1 3 6, 1 2 4}"])

        assert [spec.overrides["lbp_lengths"] for spec in specs] == [
            [1, 3, 6],
            [1, 2, 4],
        ]
        assert [spec.variant for spec in specs] == [
            "lbp_lengths=[1, 3, 6]",
            "lbp_lengths=[1, 2, 4]",
        ]

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("{1 3 6}", [[1, 3, 6]]),
            ("{1 3, 4 6}", [[1, 3], [4, 6]]),
            ("{ 1 3 6 ,  1 2 4 }", [[1, 3, 6], [1, 2, 4]]),
        ],
    )
    def test_single_uniform_and_padded_sets(self, raw, expected):
        specs = _expand_sweeps("TDM", [f"lbp_lengths={raw}"])

        assert [spec.overrides["lbp_lengths"] for spec in specs] == expected

    def test_duplicate_tuples_are_preserved_as_duplicate_runs(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths={1 3 6, 1 3 6}"])

        assert [spec.overrides["lbp_lengths"] for spec in specs] == [
            [1, 3, 6],
            [1, 3, 6],
        ]

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("{1,3,6}", [[1], [3], [6]]),
            ("{6}", [[6]]),
            ("{1, 3, 6}", [[1], [3], [6]]),
            ("{1,3} {4,6}", [[1, 4], [1, 6], [3, 4], [3, 6]]),
        ],
    )
    def test_legacy_brace_inputs_keep_existing_expansion(self, raw, expected):
        specs = _expand_sweeps("TDM", [f"lbp_lengths={raw}"])

        assert [spec.overrides["lbp_lengths"] for spec in specs] == expected

    def test_weight_ev_uses_tuple_set_arity_without_loading_model(self):
        args = [
            "lbp_lengths={1 3 6, 3 6 9}",
            "lbp_weights=EV(25)",
        ]
        parsed = [_parse_sweep_arg(arg) for arg in args]
        store = MagicMock()

        count = cli_module._lbp_length_count_for_ev(
            parsed, {}, store, Path("unused.ini"), "TDM"
        )
        specs = _expand_sweeps("TDM", args, lbp_length_count=count)

        assert count == 3
        store.load_section.assert_not_called()
        assert len(specs) == 6
        assert all(len(spec.overrides["lbp_weights"]) == 3 for spec in specs)
        assert {
            (
                tuple(spec.overrides["lbp_lengths"]),
                tuple(spec.overrides["lbp_weights"]),
            )
            for spec in specs
        } == {
            (lengths, weights)
            for lengths in ((1, 3, 6), (3, 6, 9))
            for weights in ((25, 25, 50), (25, 50, 25), (50, 25, 25))
        }

    def test_cross_product_with_non_ev_parameter(self):
        specs = _expand_sweeps(
            "TDM",
            ["lbp_lengths={1 3, 4 6}", "source={TIINGO,PV}"],
        )

        assert len(specs) == 4
        assert {
            (tuple(spec.overrides["lbp_lengths"]), spec.overrides["source"])
            for spec in specs
        } == {
            ((1, 3), "TIINGO"),
            ((1, 3), "PV"),
            ((4, 6), "TIINGO"),
            ((4, 6), "PV"),
        }

    @pytest.mark.parametrize(
        "raw",
        [
            "{1 3 6, 1 3 6 12}",
            "{6, 1 3}",
        ],
    )
    def test_mixed_arity_is_rejected_at_parse_without_weight_ev(self, raw):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg(f"lbp_lengths={raw}")

        message = str(exc_info.value)
        assert "must share one arity" in message
        assert "1-slot" in message or "3-slot" in message
        assert "2-slot" in message or "4-slot" in message
        assert raw in message

    def test_mixed_arity_is_rejected_before_weight_ev_expansion(self):
        with pytest.raises(ValueError, match="mixes 3-slot and 4-slot"):
            _expand_sweeps(
                "TDM",
                [
                    "lbp_lengths={1 3 6, 1 3 6 12}",
                    "lbp_weights=EV(25)",
                ],
            )

    def test_non_integer_token_names_token_and_argument(self):
        arg = "lbp_lengths={1 x, 2 3}"
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg(arg)

        message = str(exc_info.value)
        assert "'x'" in message
        assert arg in message

    def test_blank_member_is_rejected_after_tuple_set_trigger(self):
        with pytest.raises(ValueError, match="blank tuple"):
            _parse_sweep_arg("lbp_lengths={1 3,}")

    @pytest.mark.parametrize("raw", ["{}", "{ }", "{,}"])
    def test_empty_braces_keep_legacy_glob_errors(self, raw):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg(f"lbp_lengths={raw}")

        assert "tuple-set" not in str(exc_info.value)

    @pytest.mark.parametrize(
        "param",
        [
            "possession_lbp_lengths",
            "offensive_lbp_lengths",
            "defensive_lbp_lengths",
        ],
    )
    def test_per_universe_tuple_set_has_clean_rejection(self, param):
        with pytest.raises(ValueError, match="supported only for lbp_lengths"):
            _parse_sweep_arg(f"{param}={{1 3, 4 6}}")

    def test_tuple_set_without_weight_ev_skips_arity_preflight(self):
        parsed = [_parse_sweep_arg("lbp_lengths={1 3, 4 6}")]
        store = MagicMock()

        assert (
            cli_module._lbp_length_count_for_ev(
                parsed, {}, store, Path("unused.ini"), "TDM"
            )
            is None
        )
        store.load_section.assert_not_called()

    @pytest.mark.parametrize(
        ("args", "base_overrides"),
        [
            (["lbp_lengths={1 3, 4 6}"], {"lbp_lengths": [3, 6]}),
            (
                ["lbp_lengths={1 3, 4 6}", "lbp_lengths=[1-3] [1-3]"],
                {},
            ),
            (
                [
                    "lbp_lengths={1 3, 4 6}",
                    "lbp_lengths=EV([1-3] [1-3])",
                ],
                {},
            ),
            (
                ["lbp_lengths={1 3, 4 6}", "lbp_lengths={1 2, 3 4}"],
                {},
            ),
        ],
    )
    def test_tuple_set_eligibility_rejects_other_length_overrides(
        self, args, base_overrides
    ):
        parsed = [_parse_sweep_arg(arg) for arg in args]

        assert (
            cli_module._length_set_arity_for_weight_ev(parsed, base_overrides) is None
        )

    def test_derived_arity_flows_to_existing_infeasible_step_error(self):
        args = [
            "lbp_lengths={1 3 6 9 12, 2 4 6 8 10}",
            "lbp_weights=EV(25)",
        ]
        parsed = [_parse_sweep_arg(arg) for arg in args]
        count = cli_module._length_set_arity_for_weight_ev(parsed, {})

        assert count == 5
        with pytest.raises(ValueError, match="cannot fill 5 slots"):
            _expand_sweeps("TDM", args, lbp_length_count=count)

    def test_generated_overrides_validate_with_matching_model_arity(self):
        taa_config = TDM_TEST.taa_config
        assert taa_config is not None
        default_lbp = taa_config.default_lbp
        assert default_lbp is not None
        model = replace(
            TDM_TEST,
            taa_config=replace(
                taa_config,
                default_lbp=replace(
                    default_lbp,
                    lengths=[3, 6],
                    units=["M", "M"],
                    weights=[50, 50],
                ),
            ),
        )
        args = ["lbp_lengths={1 3, 4 6}", "lbp_weights=EV(25)"]
        parsed = [_parse_sweep_arg(arg) for arg in args]
        count = cli_module._length_set_arity_for_weight_ev(parsed, {})
        specs = _expand_sweeps("TDM", args, lbp_length_count=count)
        store = cli_module.ModelStore()

        models = [_apply_overrides(model, spec.overrides, store) for spec in specs]

        assert len(models) == 6
        assert all(
            candidate.taa_config is not None
            and candidate.taa_config.default_lbp is not None
            and len(candidate.taa_config.default_lbp.lengths)
            == len(candidate.taa_config.default_lbp.units)
            == len(candidate.taa_config.default_lbp.weights)
            == 2
            for candidate in models
        )


class TestTickerSweepErrors:
    @pytest.mark.parametrize(
        "arg", ["offensive_tickers=SPY", "offensive_tickers=SPY EFA"]
    )
    def test_bare_ticker_sweep_is_rejected_with_guidance(self, arg):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg(arg)
        message = str(exc_info.value)
        assert "--set" in message
        assert "{" in message
        assert "EV(...)" in message


class TestExistingSweepsUnaffected:
    def test_weight_ev(self):
        specs = _expand_sweeps("TDM", ["lbp_weights=EV(25)"], lbp_length_count=2)
        assert [spec.overrides["lbp_weights"] for spec in specs] == [
            [25, 75],
            [50, 50],
            [75, 25],
        ]

    def test_source_set(self):
        specs = _expand_sweeps("TDM", ["source={TIINGO,PV}"])
        assert [spec.overrides["source"] for spec in specs] == ["TIINGO", "PV"]

    def test_numeric_sweep(self):
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-3]"])
        assert [spec.overrides["lbp_lengths"] for spec in specs] == [
            [1],
            [2],
            [3],
        ]

    def test_weight_symbol_set(self):
        specs = _expand_sweeps("TDM", ["lbp_weights={EX,-EX}"])
        assert [spec.overrides["lbp_weights"] for spec in specs] == ["EX", "-EX"]


class TestTradeExecutionSweeps:
    def test_binary_enum_sweep_yields_two_string_variants(self):
        specs = _expand_sweeps("TDM", ["trade_execution={signal_close,next_close}"])

        assert [spec.overrides["trade_execution"] for spec in specs] == [
            "signal_close",
            "next_close",
        ]

    def test_set_value_reaches_shared_override_validation(self):
        result = _apply_overrides(
            TDM_TEST,
            {"trade_execution": "next_close"},
            cli_module.ModelStore(),
        )

        assert result.trade_execution == "next_close"

    def test_illegal_sweep_value_is_rejected_by_shared_validation(self):
        spec = _expand_sweeps("TDM", ["trade_execution={later_close}"])[0]

        with pytest.raises(ModelError, match="trade_execution"):
            _apply_overrides(TDM_TEST, spec.overrides, cli_module.ModelStore())


class TestFlatModelFieldSweeps:
    def test_num_defensive_assets_brace_sweep_stores_scalar_ints(self):
        specs = _expand_sweeps("TDM", ["num_defensive_assets={1,2}"])

        values = [spec.overrides["num_defensive_assets"] for spec in specs]
        assert values == [1, 2]
        assert all(type(value) is int for value in values)
        assert [spec.variant for spec in specs] == [
            "num_defensive_assets=1",
            "num_defensive_assets=2",
        ]

    def test_num_assets_brace_sweep_stores_scalar_ints(self):
        specs = _expand_sweeps("TDM", ["num_assets={1,2,3}"])

        values = [spec.overrides["num_assets"] for spec in specs]
        assert values == [1, 2, 3]
        assert all(type(value) is int for value in values)
        assert [spec.variant for spec in specs] == [
            "num_assets=1",
            "num_assets=2",
            "num_assets=3",
        ]

    def test_num_assets_range_sweep_stores_scalar_ints(self):
        specs = _expand_sweeps("TDM", ["num_assets=[1-3]"])

        values = [spec.overrides["num_assets"] for spec in specs]
        assert values == [1, 2, 3]
        assert all(type(value) is int for value in values)
        assert [spec.variant for spec in specs] == [
            "num_assets=1",
            "num_assets=2",
            "num_assets=3",
        ]

    def test_num_assets_cross_parameter_product_preserves_shapes(self):
        specs = _expand_sweeps(
            "TDM",
            ["num_assets={1,2}", "lbp_lengths=[3-4]"],
        )

        assert len(specs) == 4
        assert [
            (spec.overrides["num_assets"], spec.overrides["lbp_lengths"])
            for spec in specs
        ] == [(1, [3]), (1, [4]), (2, [3]), (2, [4])]
        assert all(type(spec.overrides["num_assets"]) is int for spec in specs)

    def test_num_assets_multi_glob_is_rejected(self):
        with pytest.raises(
            ValueError,
            match="requires exactly one value per combination",
        ):
            _expand_sweeps("TDM", ["num_assets=[1-2] [3-4]"])

    @pytest.mark.parametrize(
        ("arg", "param"),
        [
            ("start_balance={10000,20000}", "start_balance"),
            ("trading_frequency={ME,W}", "trading_frequency"),
            ("open_run={0,1}", "open_run"),
            ("family={a,b}", "family"),
        ],
    )
    def test_non_int_model_field_is_not_sweepable(self, arg, param):
        with pytest.raises(ValueError) as exc_info:
            _parse_sweep_arg(arg)

        message = str(exc_info.value)
        assert param in message
        assert "not sweepable" in message
        assert "--set" in message

    def test_warmup_days_sweep_reaches_derived_field_guard(self):
        specs = _expand_sweeps("TDM", ["warmup_days={1,2}"])

        assert [spec.overrides["warmup_days"] for spec in specs] == [1, 2]
        assert all(type(spec.overrides["warmup_days"]) is int for spec in specs)
        with pytest.raises(
            ValueError,
            match="Derived Model field 'warmup_days' cannot be overridden",
        ):
            _apply_overrides(
                TDM_TEST,
                specs[0].overrides,
                cli_module.ModelStore(),
            )


class TestPreflightSource:
    def test_base_override_wins(self):
        parsed = [_parse_sweep_arg("source={TIINGO,PV}")]

        assert _preflight_source(parsed, {"source": "YF"}) == "YF"

    def test_first_source_sweep_value_used_without_base(self):
        parsed = [_parse_sweep_arg("source={TIINGO,PV}")]

        assert _preflight_source(parsed, {}) == "TIINGO"

    def test_no_source_returns_none(self):
        parsed = [_parse_sweep_arg("lbp_weights=EV(25)")]

        assert _preflight_source(parsed, {}) is None


# ---------------------------------------------------------------------------
# --sweep single-model restriction and --dry-run (multi-section resolution)
#
# NOTE: there is no pre-existing "multi-model + --sweep expands to N*M runs"
# test to remove here — that behavior lived only in main()'s per-model loop
# and was never unit-tested directly. The restriction tests below cover its
# replacement behavior (--sweep now hard-errors on anything but exactly one
# resolved model) instead.
# ---------------------------------------------------------------------------


def _write_ini(path, content: str):
    path.write_text(content)
    return path


@pytest.fixture()
def multi_config_dir(tmp_path):
    """A config_dir with a multi-section file, an ambiguous bare name spread
    across two files, and one unambiguous solo model."""
    _write_ini(
        tmp_path / "multi.ini",
        (
            "[A]\nstrategy: ASSET\ndescription: a\ntickers: SPY\n\n"
            "[B]\nstrategy: ASSET\ndescription: b\ntickers: VOO\n"
        ),
    )
    _write_ini(
        tmp_path / "file_a.ini",
        ("[DUPLICATE]\nstrategy: ASSET\ndescription: dup a\ntickers: SPY\n"),
    )
    _write_ini(
        tmp_path / "file_b.ini",
        ("[DUPLICATE]\nstrategy: ASSET\ndescription: dup b\ntickers: VOO\n"),
    )
    _write_ini(
        tmp_path / "solo.ini",
        ("[SOLO]\nstrategy: ASSET\ndescription: solo\ntickers: SPY\n"),
    )
    return tmp_path


def _write_verify_defaults(path: Path, end_date: str = "2026-07-31") -> None:
    _write_ini(
        path / "defaults.ini",
        (
            "[DEFAULT]\n"
            "source: YF\n"
            "start_date: 1998-01-01\n"
            f"end_date: {end_date}\n"
            "start_balance: 1000\n"
            "risk_free_ticker: FRED|DTB3\n"
            "benchmark_ticker: SPY\n"
            "inflation_ticker: FRED|CPIAUCSL\n"
            "num_assets: 1\n"
            "trading_frequency: ME\n"
        ),
    )


@pytest.fixture()
def verify_config_dir(tmp_path):
    """Config scope with explicit, expanded, and baseline-bearing models."""
    _write_verify_defaults(tmp_path)
    _write_ini(
        tmp_path / "explicit.ini",
        "[EXPLICIT]\nstrategy: ASSET\ndescription: explicit\nticker: SPY\n",
    )
    _write_ini(
        tmp_path / "verified.ini",
        (
            "[VERIFIED]\nstrategy: ASSET\ndescription: verified\nticker: SPY\n"
            "verify: 2000-01-01,2020-12-31,1000,2000,"
            "0.0500,-0.2000,1.0000,0.2500,YF\n"
        ),
    )
    _write_ini(
        tmp_path / "expanded.ini",
        (
            "[EXPANDED_A]\nstrategy: ASSET\ndescription: expanded a\nticker: SPY\n\n"
            "[EXPANDED_B]\nstrategy: ASSET\ndescription: expanded b\nticker: VOO\n"
        ),
    )
    return tmp_path


@pytest.fixture()
def malformed_verify_config_dir(tmp_path):
    _write_verify_defaults(tmp_path)
    _write_ini(
        tmp_path / "malformed.ini",
        (
            "[MALFORMED]\nstrategy: ASSET\ndescription: malformed\nticker: SPY\n"
            "verify: definitely broken\n"
        ),
    )
    return tmp_path


@pytest.fixture()
def fallback_verify_config_dir(tmp_path):
    _write_verify_defaults(tmp_path, end_date="")
    _write_ini(
        tmp_path / "fallback.ini",
        (
            "[FALLBACK]\nstrategy: ASSET\ndescription: fallback\nticker: SPY\n"
            "verify: 2000-01-01,2020-12-31,1000,2000,"
            "0.0500,-0.2000,1.0000,0.2500,YF\n"
        ),
    )
    return tmp_path


@pytest.fixture()
def status_config_dir(tmp_path):
    """A batch file with one active and one excluded model."""
    _write_ini(
        tmp_path / "models.ini",
        (
            "[ACTIVE]\nstrategy: ASSET\ndescription: active\ntickers: SPY\n\n"
            "[EXCLUDED]\nstrategy: ASSET\ndescription: excluded\n"
            "tickers: VOO\nstatus: excluded\n"
        ),
    )
    return tmp_path


@pytest.fixture()
def only_excluded_config_dir(tmp_path):
    """A scan scope whose only two model sections are excluded."""
    _write_ini(
        tmp_path / "excluded.ini",
        ("[EXCLUDED_A]\nstatus: excluded\n\n[EXCLUDED_B]\nstatus: excluded\n"),
    )
    return tmp_path


@pytest.fixture()
def ev_config_dir(tmp_path):
    """A single TAA model with a two-slot default LBP for EV expansion."""
    _write_ini(
        tmp_path / "ev.ini",
        (
            "[EV_MODEL]\n"
            "strategy: XDM\n"
            "description: EV test model\n"
            "source: PV\n"
            "indicators: LBP\n"
            "possession_tickers:\n"
            "offensive_tickers: SPY EFA\n"
            "defensive_tickers: CASHX\n"
            "lbp_lengths: 3 6\n"
            "lbp_units: M M\n"
            "lbp_weights: 50 50\n"
        ),
    )
    return tmp_path


@pytest.fixture()
def ev_five_slot_config_dir(tmp_path):
    """A TAA model whose five-slot LBP makes EV(25) infeasible."""
    _write_ini(
        tmp_path / "ev-five-slot.ini",
        (
            "[EV_FIVE_SLOT]\n"
            "strategy: XDM\n"
            "description: EV five-slot test model\n"
            "source: PV\n"
            "indicators: LBP\n"
            "possession_tickers:\n"
            "offensive_tickers: SPY EFA\n"
            "defensive_tickers: CASHX\n"
            "lbp_lengths: 1 3 6 9 12\n"
            "lbp_units: M M M M M\n"
            "lbp_weights: 20 20 20 20 20\n"
        ),
    )
    return tmp_path


@pytest.fixture()
def ev_invalid_source_config_dir(tmp_path):
    """An EV model that hydrates only when the CLI source override is honored."""
    _write_ini(
        tmp_path / "ev-invalid-source.ini",
        (
            "[EV_INVALID_SOURCE]\n"
            "strategy: XDM\n"
            "description: EV source preflight test\n"
            "source: UNKNOWN\n"
            "indicators: LBP\n"
            "offensive_tickers: SPY\n"
            "defensive_tickers: BND\n"
            "lbp_lengths: 3 6\n"
            "lbp_units: M M\n"
            "lbp_weights: 50 50\n"
        ),
    )
    return tmp_path


def _run_cli(monkeypatch, argv: list[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["tassall"] + argv)
    cli_module.main()


@pytest.mark.parametrize("field", ["key", "name"])
def test_identity_and_label_set_parse_as_strings(field):
    assert _parse_set_arg(f"{field}=X") == (field, "X")


def test_unknown_set_lists_real_fields(monkeypatch, multi_config_dir, capsys):
    with pytest.raises(SystemExit) as error:
        _run_cli(
            monkeypatch,
            ["SOLO", "--config-dir", str(multi_config_dir), "--set", "unknown=X"],
        )
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert "Unknown Model field: 'unknown'" in message
    valid = ast.literal_eval(message.split("Valid fields: ")[1])
    assert {"key", "name"} <= set(valid) and "title" not in valid


@pytest.mark.parametrize(
    ("field", "reason"),
    [("key", "the model's identity"), ("name", "display annotation")],
)
def test_cli_refuses_fixed_identity_and_label(monkeypatch, capsys, field, reason):
    _run_cli(monkeypatch, ["TDM", "--set", f"{field}=X"])
    output = capsys.readouterr().out
    assert "=== Run Summary ===" in output
    assert f"Model field '{field}' is {reason}" in output


@pytest.mark.parametrize("field", ["key", "name"])
@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("X", "not sweepable"),
        ("{A,B}", "not sweepable"),
        ("{1,2}", "not sweepable"),
        ("[1-2]", "not sweepable"),
        ("{1 2,3 4}", "explicit length tuple-set"),
    ],
)
def test_cli_refuses_identity_and_label_sweeps(
    monkeypatch, multi_config_dir, capsys, field, value, reason
):
    runner = MagicMock()
    monkeypatch.setattr(cli_module.Orchestrator, "run_batch", runner)
    with pytest.raises(SystemExit) as error:
        _run_cli(
            monkeypatch,
            [
                "SOLO",
                "--config-dir",
                str(multi_config_dir),
                "--sweep",
                f"{field}={value}",
            ],
        )
    assert error.value.code == 2
    assert reason in capsys.readouterr().err
    runner.assert_not_called()


def test_dry_run_key_override(monkeypatch, multi_config_dir, capsys):
    args = ["SOLO", "--config-dir", str(multi_config_dir), "--dry-run"]
    assert _run_cli(monkeypatch, args + ["--set", "key=X"]) is None
    assert "1 run(s) would be executed." in capsys.readouterr().out
    with pytest.raises(SystemExit) as error:
        _run_cli(monkeypatch, args + ["--sweep", "key=[1-2]"])
    assert error.value.code == 2
    output = capsys.readouterr()
    assert "not sweepable" in output.err
    assert not output.out


@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_title_set_is_unknown(monkeypatch, capsys, extra):
    runner = MagicMock()
    monkeypatch.setattr(cli_module.Orchestrator, "run_batch", runner)
    with pytest.raises(SystemExit) as error:
        _run_cli(monkeypatch, ["TDM", "--set", "title=X", *extra])
    assert error.value.code == 2
    output = capsys.readouterr()
    assert "Unknown Model field: 'title'" in output.err
    assert "Run Summary" not in output.out
    runner.assert_not_called()


@pytest.mark.parametrize("field", ["title", "unknown"])
@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("X", "No glob tokens found"),
        ("{A,B}", "invalid literal for int()"),
        ("[bad]", "Unrecognised sweep glob token"),
        ("[1-2:0]", "range() arg 3 must not be zero"),
        ("{1 2,3 4}", "explicit length tuple-set"),
    ],
)
def test_unknown_sweep_parse_error(monkeypatch, capsys, field, value, message):
    runner = MagicMock()
    monkeypatch.setattr(cli_module.Orchestrator, "run_batch", runner)
    with pytest.raises(SystemExit) as error:
        _run_cli(monkeypatch, ["TDM", "--sweep", f"{field}={value}"])
    assert error.value.code == 2
    assert message in capsys.readouterr().err
    runner.assert_not_called()


@pytest.mark.parametrize("field", ["title", "unknown"])
@pytest.mark.parametrize(("value", "count"), [("[2-1]", 0), ("[1-2]", 2)])
def test_unknown_sweep_preview(monkeypatch, capsys, field, value, count):
    _run_cli(monkeypatch, ["TDM", "--dry-run", "--sweep", f"{field}={value}"])
    assert f"{count} run(s) would be executed." in capsys.readouterr().out


@pytest.mark.parametrize("field", ["title", "unknown"])
def test_empty_unknown_sweep(monkeypatch, capsys, field):
    original = cli_module.Orchestrator.run_batch

    def run_batch(self, **kwargs):
        assert kwargs["runs"] == []
        return original(self, **kwargs)

    monkeypatch.setattr(cli_module.Orchestrator, "run_batch", run_batch)
    _run_cli(monkeypatch, ["TDM", "--workers", "1", "--sweep", f"{field}=[2-1]"])
    summary = (
        capsys.readouterr().out.split("=== Run Summary ===")[1].strip().splitlines()
    )
    assert len(summary) == 1 and summary[0].startswith("Model,Strategy,")


def test_numeric_title_sweep_fails_each_run(monkeypatch, capsys):
    _run_cli(monkeypatch, ["TDM", "--workers", "1", "--sweep", "title={1,2}"])
    block = capsys.readouterr().out.split("=== Run Summary ===")[1].strip().splitlines()
    header, first, second = block
    assert header.startswith("Model,Strategy,")
    for value, row in enumerate([first, second], start=1):
        assert (
            f"title={value},ERROR: Unknown Model field(s) in sweep overrides: ['title']"
            in row
        )


class TestLogLevelResolution:
    @pytest.mark.parametrize(
        ("debug_flag", "info_flag", "env", "expected"),
        [
            (True, False, {}, logging.DEBUG),
            (False, True, {}, logging.INFO),
            (False, False, {}, logging.WARNING),
            (True, True, {}, logging.DEBUG),
            (False, False, {"TASSALL_DEBUG": "1"}, logging.DEBUG),
            (False, True, {"TASSALL_DEBUG": "yes"}, logging.DEBUG),
            (False, True, {"TASSALL_DEBUG": "0"}, logging.INFO),
            (False, False, {"TASSALL_DEBUG": ""}, logging.WARNING),
        ],
    )
    def test_resolves_combined_precedence(
        self,
        debug_flag,
        info_flag,
        env,
        expected,
    ):
        assert _resolve_log_level(debug_flag, info_flag, env) == expected

    @pytest.mark.parametrize(
        ("debug_flag", "info_flag", "env", "config_default", "expected"),
        [
            (False, False, {}, "info", logging.INFO),
            (False, False, {}, "debug", logging.DEBUG),
            (False, True, {}, "debug", logging.INFO),
            (True, False, {}, "info", logging.DEBUG),
            (False, True, {"TASSALL_DEBUG": "1"}, "quiet", logging.DEBUG),
        ],
    )
    def test_config_default_is_no_flag_fallback(
        self,
        debug_flag,
        info_flag,
        env,
        config_default,
        expected,
    ):
        assert (
            _resolve_log_level(
                debug_flag,
                info_flag,
                env,
                config_default,
            )
            == expected
        )

    @pytest.mark.parametrize(
        "value", [None, "", " ", "0", "false", "FALSE", "no", "off"]
    )
    def test_env_truthy_false_values(self, value):
        assert _env_truthy(value) is False

    @pytest.mark.parametrize("value", ["1", "true", "yes", "on", "debug"])
    def test_env_truthy_other_values(self, value):
        assert _env_truthy(value) is True


class TestWorkerResolution:
    def test_cli_precedes_config(self):
        assert _resolve_workers(3, 5) == 3

    def test_config_precedes_auto(self):
        assert _resolve_workers(None, 4) == 4

    def test_auto_uses_half_cpu_count(self, monkeypatch):
        monkeypatch.setattr(cli_module.os, "cpu_count", lambda: 8)
        assert _resolve_workers(None, None) == 4

    def test_auto_floors_at_one(self, monkeypatch):
        monkeypatch.setattr(cli_module.os, "cpu_count", lambda: 1)
        assert _resolve_workers(None, None) == 1

    def test_cli_rejects_non_positive(self):
        with pytest.raises(ValueError, match="positive"):
            _resolve_workers(0, None)

    def test_windows_caps_explicit_and_auto(self, monkeypatch):
        monkeypatch.setattr(cli_module.sys, "platform", "win32")
        monkeypatch.setattr(cli_module.os, "cpu_count", lambda: 128)
        assert _resolve_workers(100, None) == 61
        assert _resolve_workers(None, None) == 61


class TestMainArgValidation:
    """main()'s argparse-level validation errors (exit code 2 + stderr)."""

    def test_malformed_app_config_is_clean_parser_error(
        self,
        monkeypatch,
        tmp_path,
        capsys,
    ):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "tassall.toml").write_text("[paths", encoding="utf-8")

        with pytest.raises(SystemExit):
            _run_cli(monkeypatch, ["SOLO"])

        err = capsys.readouterr().err
        assert "invalid TOML" in err
        assert "Traceback" not in err

    def test_all_with_explicit_target_errors(
        self, monkeypatch, multi_config_dir, capsys
    ):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch, ["SOLO", "--all", "--config-dir", str(multi_config_dir)]
            )
        assert "Cannot combine explicit target(s) with --all" in capsys.readouterr().err

    def test_no_targets_errors(self, monkeypatch, multi_config_dir, capsys):
        with pytest.raises(SystemExit):
            _run_cli(monkeypatch, ["--config-dir", str(multi_config_dir)])
        assert "Specify at least one model" in capsys.readouterr().err

    def test_non_positive_workers_maps_to_parser_error(
        self, monkeypatch, multi_config_dir, capsys
    ):
        monkeypatch.setattr(cli_module, "Orchestrator", MagicMock())

        with pytest.raises(SystemExit) as exc_info:
            _run_cli(
                monkeypatch,
                [
                    "SOLO",
                    "--config-dir",
                    str(multi_config_dir),
                    "--workers",
                    "0",
                ],
            )

        assert exc_info.value.code == 2
        assert "--workers must be a positive integer" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "removed_flag",
        ["--dump-excel", "--generate-excel", "--summary-excel"],
    )
    def test_removed_excel_flags_are_unrecognized(
        self, monkeypatch, capsys, removed_flag
    ):
        with pytest.raises(SystemExit) as exc_info:
            _run_cli(monkeypatch, ["SOLO", removed_flag])

        assert exc_info.value.code == 2
        assert f"unrecognized arguments: {removed_flag}" in capsys.readouterr().err

    def test_malformed_set_arg_errors(self, monkeypatch, multi_config_dir, capsys):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "SOLO",
                    "--config-dir",
                    str(multi_config_dir),
                    "--set",
                    "start_date1872-01-01",
                ],
            )
        assert "Expected format" in capsys.readouterr().err

    @pytest.mark.parametrize(
        ("extra_args", "flag"),
        [
            (["--set", "source=PV"], "--set"),
            (["--sweep", "num_assets=[1-2]"], "--sweep"),
            (["--dry-run"], "--dry-run"),
            (["--workers", "2"], "--workers"),
        ],
    )
    def test_verify_rejects_perturbing_modes_before_model_store_load(
        self,
        monkeypatch,
        capsys,
        extra_args,
        flag,
    ):
        class BoomStore:
            def __init__(self, *args, **kwargs):
                raise AssertionError("ModelStore must not be constructed")

        monkeypatch.setattr(cli_module, "ModelStore", BoomStore)

        with pytest.raises(SystemExit) as exc_info:
            _run_cli(monkeypatch, ["TDM", "--verify", *extra_args])

        assert exc_info.value.code == 2
        assert f"Cannot combine --verify with {flag}" in capsys.readouterr().err

    def test_ev_dry_run_loads_default_lbp_arity(
        self,
        monkeypatch,
        ev_config_dir,
        capsys,
    ):
        _run_cli(
            monkeypatch,
            [
                "EV_MODEL",
                "--config-dir",
                str(ev_config_dir),
                "--sweep",
                "lbp_weights=EV(25)",
                "--dry-run",
            ],
        )
        out = capsys.readouterr().out
        assert "3 run(s) would be executed." in out
        assert "lbp_weights=[25, 75]" in out
        assert "lbp_weights=[75, 25]" in out
        assert "lbp_weights=[0, 100]" not in out

    def test_ev_infeasible_arity_is_clean_error(
        self,
        monkeypatch,
        ev_five_slot_config_dir,
        capsys,
    ):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "EV_FIVE_SLOT",
                    "--config-dir",
                    str(ev_five_slot_config_dir),
                    "--sweep",
                    "lbp_weights=EV(25)",
                    "--dry-run",
                ],
            )

        err = capsys.readouterr().err
        assert "EV(25)" in err
        assert "5 slots" in err
        assert "125" in err
        assert "> 100" in err
        assert "smaller step" in err
        assert "Traceback" not in err

    def test_source_set_makes_ev_preflight_source_aware(
        self,
        monkeypatch,
        ev_invalid_source_config_dir,
        capsys,
    ):
        _run_cli(
            monkeypatch,
            [
                "EV_INVALID_SOURCE",
                "--config-dir",
                str(ev_invalid_source_config_dir),
                "--set",
                "source=PV",
                "--sweep",
                "lbp_weights=EV(25)",
                "--dry-run",
            ],
        )

        assert "3 run(s) would be executed." in capsys.readouterr().out

    def test_source_sweep_crossed_with_ev_uses_preflight_source(
        self,
        monkeypatch,
        ev_invalid_source_config_dir,
        capsys,
    ):
        _run_cli(
            monkeypatch,
            [
                "EV_INVALID_SOURCE",
                "--config-dir",
                str(ev_invalid_source_config_dir),
                "--sweep",
                "source={PV,YF}",
                "--sweep",
                "lbp_weights=EV(25)",
                "--dry-run",
            ],
        )

        out = capsys.readouterr().out
        assert "6 run(s) would be executed." in out
        assert "source=PV;lbp_weights=[25, 75]" in out
        assert "source=YF;lbp_weights=[75, 25]" in out

    def test_source_sweep_dry_run_shows_distinct_labels(
        self,
        monkeypatch,
        multi_config_dir,
        capsys,
    ):
        _run_cli(
            monkeypatch,
            [
                "SOLO",
                "--config-dir",
                str(multi_config_dir),
                "--sweep",
                "source={TIINGO,PV}",
                "--dry-run",
            ],
        )

        out = capsys.readouterr().out
        assert "(source=TIINGO)" in out
        assert "(source=PV)" in out
        assert "2 run(s) would be executed." in out

    @pytest.mark.parametrize(
        "override_args",
        [
            ["--set", "lbp_lengths=3,6"],
            ["--sweep", "lbp-lengths={3,6}"],
            ["--sweep", "lbp_lengths=EV([1-3] [1-3])"],
        ],
    )
    def test_ev_lbp_lengths_coupling_guard(
        self,
        monkeypatch,
        ev_config_dir,
        capsys,
        override_args,
    ):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "EV_MODEL",
                    "--config-dir",
                    str(ev_config_dir),
                    "--sweep",
                    "lbp_weights=EV(25)",
                    *override_args,
                    "--dry-run",
                ],
            )
        assert (
            "EV cannot be combined with an lbp_lengths override"
            in capsys.readouterr().err
        )

    @pytest.mark.parametrize(
        "combined_args",
        [
            [
                "--set",
                "lbp_lengths=3,6",
                "--sweep",
                "lbp_lengths={1 3 6}",
            ],
            [
                "--sweep",
                "lbp_lengths={1 3 6}",
                "--sweep",
                "lbp_lengths=[1-3] [1-3]",
            ],
            [
                "--sweep",
                "lbp_lengths={1 3 6}",
                "--sweep",
                "lbp_lengths=EV([1-3] [1-3])",
            ],
            [
                "--sweep",
                "lbp_lengths={1 3 6}",
                "--sweep",
                "lbp_lengths={2 4 6}",
            ],
            [
                "--sweep",
                "lbp_lengths={1 3 6}",
                "--sweep",
                "lbp_lengths={1 3 6 9}",
            ],
        ],
    )
    @pytest.mark.parametrize("weight_first", [False, True])
    def test_tuple_set_carveout_rejects_any_second_length_override(
        self,
        monkeypatch,
        ev_config_dir,
        capsys,
        combined_args,
        weight_first,
    ):
        weight_args = ["--sweep", "lbp_weights=EV(25)"]
        sweep_args = (
            [*weight_args, *combined_args]
            if weight_first
            else [*combined_args, *weight_args]
        )

        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "EV_MODEL",
                    "--config-dir",
                    str(ev_config_dir),
                    *sweep_args,
                    "--dry-run",
                ],
            )

        assert (
            "EV cannot be combined with an lbp_lengths override"
            in capsys.readouterr().err
        )

    @pytest.mark.parametrize("weight_first", [False, True])
    def test_sole_tuple_set_crosses_with_weight_ev_in_either_order(
        self,
        monkeypatch,
        ev_config_dir,
        capsys,
        weight_first,
    ):
        tuple_args = ["--sweep", "lbp_lengths={1 3 6, 3 6 9}"]
        weight_args = ["--sweep", "lbp_weights=EV(25)"]
        sweep_args = (
            [*weight_args, *tuple_args] if weight_first else [*tuple_args, *weight_args]
        )

        _run_cli(
            monkeypatch,
            [
                "EV_MODEL",
                "--config-dir",
                str(ev_config_dir),
                *sweep_args,
                "--dry-run",
            ],
        )

        out = capsys.readouterr().out
        assert "6 run(s) would be executed." in out
        assert "lbp_lengths=[1, 3, 6]" in out
        assert "lbp_weights=[50, 25, 25]" in out

    def test_ev_model_without_default_lbp_is_clean_error(
        self,
        monkeypatch,
        multi_config_dir,
        capsys,
    ):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "SOLO",
                    "--config-dir",
                    str(multi_config_dir),
                    "--sweep",
                    "lbp_weights=EV(25)",
                    "--dry-run",
                ],
            )
        err = capsys.readouterr().err
        assert "has no default LBP config required by EV" in err
        assert "Traceback" not in err


class TestSweepSingleModelRestriction:
    def test_sweep_with_filename_target_errors(
        self, monkeypatch, multi_config_dir, capsys
    ):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "multi.ini",
                    "--config-dir",
                    str(multi_config_dir),
                    "--sweep",
                    "num_assets=[1-2]",
                    "--dry-run",
                ],
            )
        assert "--sweep requires exactly one resolved model" in capsys.readouterr().err

    def test_sweep_with_all_errors(self, monkeypatch, multi_config_dir, capsys):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "--all",
                    "--config-dir",
                    str(multi_config_dir),
                    "--sweep",
                    "num_assets=[1-2]",
                    "--dry-run",
                ],
            )
        assert "--sweep requires exactly one resolved model" in capsys.readouterr().err

    def test_sweep_with_ambiguous_bare_name_errors(
        self, monkeypatch, multi_config_dir, capsys
    ):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "DUPLICATE",
                    "--config-dir",
                    str(multi_config_dir),
                    "--sweep",
                    "num_assets=[1-2]",
                    "--dry-run",
                ],
            )
        assert "--sweep requires exactly one resolved model" in capsys.readouterr().err

    def test_sweep_with_file_section_still_works(
        self, monkeypatch, multi_config_dir, capsys
    ):
        """file.ini:SECTION disambiguates even when the bare name is
        ambiguous elsewhere in the same scan scope."""
        target = f"{(multi_config_dir / 'file_a.ini').as_posix()}:DUPLICATE"
        _run_cli(
            monkeypatch,
            [
                target,
                "--config-dir",
                str(multi_config_dir),
                "--sweep",
                "num_assets=[1-2]",
                "--dry-run",
            ],
        )
        out = capsys.readouterr().out
        assert "2 run(s) would be executed." in out

    def test_sweep_with_single_bare_name_still_works(
        self, monkeypatch, multi_config_dir, capsys
    ):
        _run_cli(
            monkeypatch,
            [
                "SOLO",
                "--config-dir",
                str(multi_config_dir),
                "--sweep",
                "num_assets=[1-2]",
                "--dry-run",
            ],
        )
        out = capsys.readouterr().out
        assert "2 run(s) would be executed." in out

    def test_sweep_uses_post_filter_target_count(
        self, monkeypatch, status_config_dir, capsys
    ):
        _run_cli(
            monkeypatch,
            [
                "models.ini",
                "--config-dir",
                str(status_config_dir),
                "--sweep",
                "num_assets=[1-2]",
                "--dry-run",
            ],
        )
        out = capsys.readouterr().out
        assert "ACTIVE [models.ini]" in out
        assert "2 run(s) would be executed." in out

        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    "models.ini",
                    "--config-dir",
                    str(status_config_dir),
                    "--with-excluded",
                    "--sweep",
                    "num_assets=[1-2]",
                    "--dry-run",
                ],
            )
        assert "--sweep requires exactly one resolved model" in capsys.readouterr().err


class TestVerifyMode:
    @staticmethod
    def _mock_orchestrator(monkeypatch, results):
        orchestrator = MagicMock()
        orchestrator.run_verify.return_value = results
        factory = MagicMock(return_value=orchestrator)
        monkeypatch.setattr(cli_module, "Orchestrator", factory)
        return orchestrator

    def test_builds_only_three_pinned_overrides_and_prints_pass(
        self,
        monkeypatch,
        verify_config_dir,
        capsys,
    ):
        orchestrator = self._mock_orchestrator(
            monkeypatch,
            [VerifyResult(key="VERIFIED", passed=True)],
        )

        _run_cli(
            monkeypatch,
            ["VERIFIED", "--verify", "--config-dir", str(verify_config_dir)],
        )

        checks = orchestrator.run_verify.call_args.kwargs["checks"]
        spec, baseline = checks[0]
        assert spec.target_model.endswith(":VERIFIED")
        assert spec.overrides == {
            "start_date": date(2000, 1, 1),
            "end_date": date(2020, 12, 31),
            "start_balance": 1000.0,
        }
        assert "source" not in spec.overrides
        assert baseline.data_source == "YF"
        assert "PASS,VERIFIED" in capsys.readouterr().out

    @pytest.mark.parametrize(
        ("excel_args", "expected_results", "expected_assets"),
        [
            ([], False, False),
            (["--excel-results"], True, False),
            (["--excel-results-with-assets"], True, True),
            (
                ["--excel-results", "--excel-results-with-assets"],
                True,
                True,
            ),
        ],
    )
    def test_excel_asset_flags_are_derived_for_verify(
        self,
        monkeypatch,
        verify_config_dir,
        excel_args,
        expected_results,
        expected_assets,
    ):
        orchestrator = self._mock_orchestrator(
            monkeypatch,
            [VerifyResult(key="VERIFIED", passed=True)],
        )

        _run_cli(
            monkeypatch,
            [
                "VERIFIED",
                "--verify",
                "--config-dir",
                str(verify_config_dir),
                *excel_args,
            ],
        )

        kwargs = orchestrator.run_verify.call_args.kwargs
        assert kwargs["excel_results"] is expected_results
        assert kwargs["excel_assets"] is expected_assets

    def test_pinned_end_replaces_model_store_today_fallback(
        self,
        monkeypatch,
        fallback_verify_config_dir,
    ):
        store = cli_module.ModelStore(config_dir=fallback_verify_config_dir)
        assert store.load("FALLBACK").end_date == date.today()
        orchestrator = self._mock_orchestrator(
            monkeypatch,
            [VerifyResult(key="FALLBACK", passed=True)],
        )

        _run_cli(
            monkeypatch,
            [
                "FALLBACK",
                "--verify",
                "--config-dir",
                str(fallback_verify_config_dir),
            ],
        )

        spec, _ = orchestrator.run_verify.call_args.kwargs["checks"][0]
        assert spec.overrides["end_date"] == date(2020, 12, 31)

    @pytest.mark.parametrize("target", ["EXPLICIT", "explicit.ini:EXPLICIT"])
    def test_explicit_model_without_baseline_is_noted(
        self,
        monkeypatch,
        verify_config_dir,
        capsys,
        target,
    ):
        class BoomOrchestrator:
            def __init__(self, *args, **kwargs):
                raise AssertionError("nothing to verify must not build Orchestrator")

        monkeypatch.setattr(cli_module, "Orchestrator", BoomOrchestrator)

        _run_cli(
            monkeypatch,
            [target, "--verify", "--config-dir", str(verify_config_dir)],
        )

        out = capsys.readouterr().out
        assert "EXPLICIT: no verify: line, nothing to check" in out
        assert "nothing to verify" in out

    def test_whole_file_no_baseline_sections_are_silent(
        self,
        monkeypatch,
        verify_config_dir,
        capsys,
    ):
        _run_cli(
            monkeypatch,
            ["expanded.ini", "--verify", "--config-dir", str(verify_config_dir)],
        )

        out = capsys.readouterr().out
        assert "no verify: line" not in out
        assert "nothing to verify" in out

    def test_all_silently_skips_missing_baselines(
        self,
        monkeypatch,
        verify_config_dir,
        capsys,
    ):
        orchestrator = self._mock_orchestrator(
            monkeypatch,
            [VerifyResult(key="VERIFIED", passed=True)],
        )

        _run_cli(
            monkeypatch,
            ["--all", "--verify", "--config-dir", str(verify_config_dir)],
        )

        assert len(orchestrator.run_verify.call_args.kwargs["checks"]) == 1
        assert "no verify: line" not in capsys.readouterr().out

    def test_all_verify_ignores_unloadable_baseline_less_model(
        self,
        monkeypatch,
        tmp_path,
        capsys,
    ):
        # A broken, baseline-less model must not abort --all --verify: the
        # partition reads only its (absent) raw verify line and never hydrates
        # it, so the model that does have a baseline is still verified.
        _write_verify_defaults(tmp_path)
        _write_ini(
            tmp_path / "verified.ini",
            (
                "[VERIFIED]\nstrategy: ASSET\ndescription: verified\nticker: SPY\n"
                "verify: 2000-01-01,2020-12-31,1000,2000,"
                "0.0500,-0.2000,1.0000,0.2500,YF\n"
            ),
        )
        _write_ini(
            tmp_path / "broken.ini",
            "[BROKEN]\nstrategy: BOGUS\ndescription: broken\nticker: SPY\n",
        )
        orchestrator = self._mock_orchestrator(
            monkeypatch,
            [VerifyResult(key="VERIFIED", passed=True)],
        )

        _run_cli(
            monkeypatch,
            ["--all", "--verify", "--config-dir", str(tmp_path)],
        )

        checks = orchestrator.run_verify.call_args.kwargs["checks"]
        assert [spec.target_model.split(":")[-1] for spec, _ in checks] == ["VERIFIED"]
        assert "PASS,VERIFIED" in capsys.readouterr().out

    @pytest.mark.parametrize(
        "argv",
        [["pv.ini", "--verify"], ["--all", "--verify"]],
    )
    def test_excluded_baselined_model_is_verified_without_with_excluded(
        self,
        monkeypatch,
        tmp_path,
        capsys,
        argv,
    ):
        # status: excluded keeps a model out of normal --all runs but must not
        # hide it from --verify: the baseline is the opt-in gate. Neither file
        # expansion nor --all should require --with-excluded here.
        _write_verify_defaults(tmp_path)
        _write_ini(
            tmp_path / "pv.ini",
            (
                "[PVCHECK]\nstrategy: ASSET\ndescription: pv check\nticker: SPY\n"
                "status: excluded\n"
                "verify: 2000-01-01,2020-12-31,1000,2000,"
                "0.0500,-0.2000,1.0000,0.2500,YF\n"
            ),
        )
        orchestrator = self._mock_orchestrator(
            monkeypatch,
            [VerifyResult(key="PVCHECK", passed=True)],
        )

        _run_cli(monkeypatch, [*argv, "--config-dir", str(tmp_path)])

        checks = orchestrator.run_verify.call_args.kwargs["checks"]
        assert [spec.target_model.split(":")[-1] for spec, _ in checks] == ["PVCHECK"]
        assert "PASS,PVCHECK" in capsys.readouterr().out

    def test_mixed_targets_retain_per_section_provenance(
        self,
        monkeypatch,
        verify_config_dir,
        capsys,
    ):
        _run_cli(
            monkeypatch,
            [
                "EXPLICIT",
                "expanded.ini",
                "--verify",
                "--config-dir",
                str(verify_config_dir),
            ],
        )

        out = capsys.readouterr().out
        assert "EXPLICIT: no verify: line, nothing to check" in out
        assert "EXPANDED_A: no verify: line" not in out
        assert "EXPANDED_B: no verify: line" not in out

    def test_malformed_baseline_aborts_before_orchestrator(
        self,
        monkeypatch,
        malformed_verify_config_dir,
        capsys,
    ):
        class BoomOrchestrator:
            def __init__(self, *args, **kwargs):
                raise AssertionError("malformed baseline must abort before execution")

        monkeypatch.setattr(cli_module, "Orchestrator", BoomOrchestrator)

        with pytest.raises(SystemExit) as exc_info:
            _run_cli(
                monkeypatch,
                [
                    "MALFORMED",
                    "--verify",
                    "--config-dir",
                    str(malformed_verify_config_dir),
                ],
            )

        assert exc_info.value.code == 2
        err = capsys.readouterr().err
        assert "Model 'MALFORMED'" in err
        assert "Expected fields" in err
        assert "Traceback" not in err

    def test_malformed_baseline_does_not_affect_normal_run(
        self,
        monkeypatch,
        malformed_verify_config_dir,
    ):
        orchestrator = MagicMock()
        orchestrator.run_batch.return_value = []
        monkeypatch.setattr(cli_module, "Orchestrator", lambda **kwargs: orchestrator)

        _run_cli(
            monkeypatch,
            ["MALFORMED", "--config-dir", str(malformed_verify_config_dir)],
        )

        orchestrator.run_batch.assert_called_once()

    def test_mismatch_sets_exit_one(
        self,
        monkeypatch,
        verify_config_dir,
        capsys,
    ):
        self._mock_orchestrator(
            monkeypatch,
            [
                VerifyResult(
                    key="VERIFIED",
                    passed=False,
                    diffs=["final: 2000 -> 1999"],
                )
            ],
        )

        with pytest.raises(SystemExit) as exc_info:
            _run_cli(
                monkeypatch,
                ["VERIFIED", "--verify", "--config-dir", str(verify_config_dir)],
            )

        assert exc_info.value.code == 1
        assert "final: 2000 -> 1999" in capsys.readouterr().out


class TestDryRun:
    def test_prints_resolved_list_and_total_count(
        self, monkeypatch, multi_config_dir, capsys
    ):
        _run_cli(
            monkeypatch,
            ["multi.ini", "--config-dir", str(multi_config_dir), "--dry-run"],
        )
        out = capsys.readouterr().out
        assert "A [multi.ini]" in out
        assert "B [multi.ini]" in out
        assert "2 run(s) would be executed." in out

    def test_does_not_construct_orchestrator(self, monkeypatch, multi_config_dir):
        constructed = {"count": 0}

        class BoomOrchestrator:
            def __init__(self, *args, **kwargs):
                constructed["count"] += 1

        monkeypatch.setattr(cli_module, "Orchestrator", BoomOrchestrator)
        _run_cli(
            monkeypatch, ["SOLO", "--config-dir", str(multi_config_dir), "--dry-run"]
        )
        assert constructed["count"] == 0

    def test_dry_run_plans_display_family_override(
        self, monkeypatch, multi_config_dir, capsys
    ):
        _run_cli(
            monkeypatch,
            [
                "SOLO",
                "--config-dir",
                str(multi_config_dir),
                "--set",
                "family=Core",
                "--dry-run",
            ],
        )
        assert "1 run(s) would be executed" in capsys.readouterr().out

    def test_does_not_call_run_batch(self, monkeypatch, multi_config_dir):
        mock_orchestrator = MagicMock()
        monkeypatch.setattr(
            cli_module, "Orchestrator", lambda **kwargs: mock_orchestrator
        )
        _run_cli(
            monkeypatch, ["--all", "--config-dir", str(multi_config_dir), "--dry-run"]
        )
        mock_orchestrator.run_batch.assert_not_called()

    def test_works_with_all(self, monkeypatch, multi_config_dir, capsys):
        _run_cli(
            monkeypatch, ["--all", "--config-dir", str(multi_config_dir), "--dry-run"]
        )
        out = capsys.readouterr().out
        assert "5 run(s) would be executed." in out

    def test_works_with_ambiguous_bare_name(
        self, monkeypatch, multi_config_dir, capsys
    ):
        _run_cli(
            monkeypatch,
            ["DUPLICATE", "--config-dir", str(multi_config_dir), "--dry-run"],
        )
        out = capsys.readouterr().out
        assert "DUPLICATE [file_a.ini]" in out
        assert "DUPLICATE [file_b.ini]" in out
        assert "2 run(s) would be executed." in out


class TestExcludedStatusCliResolution:
    @pytest.mark.parametrize("target_args", [["--all"], ["models.ini"]])
    def test_implicit_targets_filter_and_flag_restores(
        self,
        monkeypatch,
        status_config_dir,
        capsys,
        target_args,
    ):
        common = [*target_args, "--config-dir", str(status_config_dir), "--dry-run"]
        _run_cli(monkeypatch, common)
        filtered = capsys.readouterr().out
        assert "ACTIVE [models.ini]" in filtered
        assert "EXCLUDED [models.ini]" not in filtered
        assert "1 run(s) would be executed." in filtered

        _run_cli(monkeypatch, [*common, "--with-excluded"])
        included = capsys.readouterr().out
        assert "ACTIVE [models.ini]" in included
        assert "EXCLUDED [models.ini]" in included
        assert "2 run(s) would be executed." in included

    @pytest.mark.parametrize(
        "target",
        ["EXCLUDED", "models.ini:EXCLUDED"],
    )
    def test_with_excluded_is_no_op_for_explicit_targets(
        self,
        monkeypatch,
        status_config_dir,
        capsys,
        target,
    ):
        common = [target, "--config-dir", str(status_config_dir), "--dry-run"]
        _run_cli(monkeypatch, common)
        without_flag = capsys.readouterr().out

        _run_cli(monkeypatch, [*common, "--with-excluded"])
        with_flag = capsys.readouterr().out

        assert without_flag == with_flag
        assert "EXCLUDED [models.ini]" in with_flag

    @pytest.mark.parametrize("target_args", [["--all"], ["excluded.ini"]])
    def test_only_excluded_implicit_target_is_clean_error(
        self,
        monkeypatch,
        only_excluded_config_dir,
        capsys,
        target_args,
    ):
        with pytest.raises(SystemExit):
            _run_cli(
                monkeypatch,
                [
                    *target_args,
                    "--config-dir",
                    str(only_excluded_config_dir),
                    "--dry-run",
                ],
            )

        assert "No models resolved for the given target(s)" in capsys.readouterr().err

    def test_non_dry_run_uses_same_filtered_set(
        self,
        monkeypatch,
        status_config_dir,
        capsys,
    ):
        args = ["--all", "--config-dir", str(status_config_dir)]
        _run_cli(monkeypatch, [*args, "--dry-run"])
        dry_run = capsys.readouterr().out

        mock_orchestrator = MagicMock()
        mock_orchestrator.run_batch.return_value = []
        monkeypatch.setattr(
            cli_module,
            "Orchestrator",
            lambda **kwargs: mock_orchestrator,
        )
        _run_cli(monkeypatch, args)

        runs = mock_orchestrator.run_batch.call_args.kwargs["runs"]
        assert "ACTIVE [models.ini]" in dry_run
        assert "EXCLUDED [models.ini]" not in dry_run
        assert [run.target_model.rsplit(":", 1)[1] for run in runs] == ["ACTIVE"]


class TestRunSpecEncodingThroughOrchestrator:
    """
    RunSpec / Orchestrator are unmodified by this feature — cli.py must
    encode each resolved (file_path, section_name) as an explicit
    'file.ini:SECTION' RunSpec.target_model so Orchestrator's existing
    model_store.load(target_model, config_dir) resolves unambiguously.
    """

    def test_single_target_produces_one_explicit_run_spec(
        self, monkeypatch, multi_config_dir
    ):
        mock_orchestrator = MagicMock()
        mock_orchestrator.run_batch.return_value = []
        monkeypatch.setattr(
            cli_module, "Orchestrator", lambda **kwargs: mock_orchestrator
        )
        _run_cli(monkeypatch, ["SOLO", "--config-dir", str(multi_config_dir)])
        mock_orchestrator.run_batch.assert_called_once()
        runs = mock_orchestrator.run_batch.call_args.kwargs["runs"]
        assert len(runs) == 1
        assert runs[0].target_model.endswith(":SOLO")
        assert runs[0].target_model.startswith(multi_config_dir.as_posix())

    def test_ambiguous_bare_name_produces_one_spec_per_match_with_key(
        self, monkeypatch, multi_config_dir
    ):
        """Disambiguation folds into key as "NAME (file.ini)";
        variant stays empty — it is a sweep-permutation label only."""
        mock_orchestrator = MagicMock()
        mock_orchestrator.run_batch.return_value = []
        monkeypatch.setattr(
            cli_module, "Orchestrator", lambda **kwargs: mock_orchestrator
        )
        _run_cli(monkeypatch, ["DUPLICATE", "--config-dir", str(multi_config_dir)])
        runs = mock_orchestrator.run_batch.call_args.kwargs["runs"]
        assert len(runs) == 2
        assert all(r.variant == "" for r in runs)
        keys = {r.key for r in runs}
        assert keys == {"DUPLICATE (file_a.ini)", "DUPLICATE (file_b.ini)"}
        assert all(r.target_model.endswith(":DUPLICATE") for r in runs)

    def test_repeated_target_has_file_qualified_keys(
        self, monkeypatch, multi_config_dir
    ):
        orchestrator = MagicMock()
        orchestrator.run_batch.return_value = []
        monkeypatch.setattr(cli_module, "Orchestrator", lambda **kwargs: orchestrator)
        _run_cli(monkeypatch, ["SOLO", "SOLO", "--config-dir", str(multi_config_dir)])
        runs = orchestrator.run_batch.call_args.kwargs["runs"]
        assert [run.key for run in runs] == ["SOLO (solo.ini)"] * 2

    def test_unambiguous_targets_have_empty_key(self, monkeypatch, multi_config_dir):
        """Unique section names (filename expansion) get no folded suffix."""
        mock_orchestrator = MagicMock()
        mock_orchestrator.run_batch.return_value = []
        monkeypatch.setattr(
            cli_module, "Orchestrator", lambda **kwargs: mock_orchestrator
        )
        _run_cli(monkeypatch, ["multi.ini", "--config-dir", str(multi_config_dir)])
        runs = mock_orchestrator.run_batch.call_args.kwargs["runs"]
        assert len(runs) == 2
        assert all(r.key == "" for r in runs)
        assert all(r.variant == "" for r in runs)


class TestAppConfigWiring:
    def test_cli_injects_tier_a_paths_from_isolated_cwd(
        self,
        monkeypatch,
        tmp_path,
    ):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "tassall.toml").write_text(
            """
[paths]
output_dir = "configured-output"
cache_dir = "configured-cache"
config_dir = "configured-models"
data_dir = "configured-custom"
[cache]
max_age_hours = 36
[logging]
default_level = "quiet"
[output]
timestamp_format = "%Y-%m-%d"
[batch]
workers = 3
""",
            encoding="utf-8",
        )

        store = MagicMock()
        store.resolve.return_value = [(tmp_path / "model.ini", "SOLO")]
        store_factory = MagicMock(return_value=store)
        monkeypatch.setattr(cli_module, "ModelStore", store_factory)

        orchestrator = MagicMock()
        orchestrator.run_batch.return_value = []
        orchestrator_factory = MagicMock(return_value=orchestrator)
        monkeypatch.setattr(cli_module, "Orchestrator", orchestrator_factory)

        _run_cli(monkeypatch, ["SOLO"])

        store_factory.assert_called_once_with(
            config_dir=Path("configured-models"),
        )
        orchestrator_factory.assert_called_once_with(
            cache_dir=Path("configured-cache"),
            force_refresh=False,
            max_cache_age_hours=36,
            config_dir=Path("configured-models"),
            data_dir=Path("configured-custom"),
            timestamp_format="%Y-%m-%d",
        )
        assert orchestrator.run_batch.call_args.kwargs["output_dir"] == Path(
            "configured-output"
        )
        assert orchestrator.run_batch.call_args.kwargs["workers"] == 3


# ---------------------------------------------------------------------------
# Excel output flags
# ---------------------------------------------------------------------------


class TestExcelOutputFlags:
    def _run_and_capture_kwargs(self, monkeypatch, multi_config_dir, argv_extra):
        mock_orchestrator = MagicMock()
        mock_orchestrator.run_batch.return_value = []
        monkeypatch.setattr(
            cli_module, "Orchestrator", lambda **kwargs: mock_orchestrator
        )
        _run_cli(
            monkeypatch, ["SOLO", "--config-dir", str(multi_config_dir)] + argv_extra
        )
        return mock_orchestrator.run_batch.call_args.kwargs

    def test_excel_summary_alone(self, monkeypatch, multi_config_dir):
        kwargs = self._run_and_capture_kwargs(
            monkeypatch, multi_config_dir, ["--excel-summary"]
        )
        assert kwargs["excel_summary"] is True
        assert kwargs["excel_results"] is False
        assert kwargs["excel_assets"] is False

    def test_excel_results_alone(self, monkeypatch, multi_config_dir):
        kwargs = self._run_and_capture_kwargs(
            monkeypatch, multi_config_dir, ["--excel-results"]
        )
        assert kwargs["excel_summary"] is False
        assert kwargs["excel_results"] is True
        assert kwargs["excel_assets"] is False

    def test_excel_results_with_assets_implies_results(
        self, monkeypatch, multi_config_dir
    ):
        kwargs = self._run_and_capture_kwargs(
            monkeypatch, multi_config_dir, ["--excel-results-with-assets"]
        )
        assert kwargs["excel_results"] is True
        assert kwargs["excel_assets"] is True
        assert kwargs["open_per_model"] is True

    def test_both_results_flags_together(self, monkeypatch, multi_config_dir):
        kwargs = self._run_and_capture_kwargs(
            monkeypatch,
            multi_config_dir,
            ["--excel-results", "--excel-results-with-assets"],
        )
        assert kwargs["excel_results"] is True
        assert kwargs["excel_assets"] is True

    def test_excel_dump_alone(self, monkeypatch, multi_config_dir):
        kwargs = self._run_and_capture_kwargs(
            monkeypatch, multi_config_dir, ["--excel-dump"]
        )
        assert kwargs["excel_dump"] is True
        assert kwargs["excel_results"] is False
        assert kwargs["excel_assets"] is False
        assert kwargs["excel_summary"] is False

    def test_both_flags_together(self, monkeypatch, multi_config_dir):
        kwargs = self._run_and_capture_kwargs(
            monkeypatch, multi_config_dir, ["--excel-summary", "--excel-results"]
        )
        assert kwargs["excel_summary"] is True
        assert kwargs["excel_results"] is True
        assert kwargs["excel_assets"] is False

    def test_neither_flag(self, monkeypatch, multi_config_dir):
        kwargs = self._run_and_capture_kwargs(monkeypatch, multi_config_dir, [])
        assert kwargs["excel_dump"] is False
        assert kwargs["excel_summary"] is False
        assert kwargs["excel_results"] is False
        assert kwargs["excel_assets"] is False

    def test_dry_run_short_circuits_before_any_excel(
        self, monkeypatch, multi_config_dir
    ):
        """--dry-run exits before the Orchestrator is even constructed, so no
        Excel of any kind (summary or per-model) can be written."""

        class BoomOrchestrator:
            def __init__(self, *args, **kwargs):
                raise AssertionError(
                    "Orchestrator must not be constructed on --dry-run"
                )

        monkeypatch.setattr(cli_module, "Orchestrator", BoomOrchestrator)
        _run_cli(
            monkeypatch,
            [
                "SOLO",
                "--config-dir",
                str(multi_config_dir),
                "--excel-summary",
                "--excel-results",
                "--dry-run",
            ],
        )
