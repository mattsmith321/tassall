"""Tests for the shared flat LBP override-key grammar."""

from tassall.model_store.lbp_override_keys import (
    LBP_OVERRIDE_ITEM_TYPE,
    LBP_OVERRIDE_KEYS,
    TAA_OVERRIDE_TYPES,
)


def test_lbp_override_key_mapping_is_complete() -> None:
    assert LBP_OVERRIDE_KEYS == {
        "lbp_lengths": ("default_lbp", "lengths"),
        "lbp_units": ("default_lbp", "units"),
        "lbp_weights": ("default_lbp", "weights"),
        "lbp_weighting": ("default_lbp", "weighting"),
        "possession_lbp_lengths": ("possession_lbp", "lengths"),
        "possession_lbp_units": ("possession_lbp", "units"),
        "possession_lbp_weights": ("possession_lbp", "weights"),
        "possession_lbp_weighting": ("possession_lbp", "weighting"),
        "offensive_lbp_lengths": ("offensive_lbp", "lengths"),
        "offensive_lbp_units": ("offensive_lbp", "units"),
        "offensive_lbp_weights": ("offensive_lbp", "weights"),
        "offensive_lbp_weighting": ("offensive_lbp", "weighting"),
        "defensive_lbp_lengths": ("defensive_lbp", "lengths"),
        "defensive_lbp_units": ("defensive_lbp", "units"),
        "defensive_lbp_weights": ("defensive_lbp", "weights"),
        "defensive_lbp_weighting": ("defensive_lbp", "weighting"),
    }


def test_lbp_override_item_types_are_complete() -> None:
    assert LBP_OVERRIDE_ITEM_TYPE == {
        "lengths": int,
        "units": str,
        "weights": int,
        "weighting": str,
    }


def test_taa_override_types_are_complete() -> None:
    assert TAA_OVERRIDE_TYPES == {
        "possession_mode": str,
        "possession_breadth_threshold": int,
    }
