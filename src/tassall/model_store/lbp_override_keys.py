"""Shared grammar for flat LBP CLI and sweep override keys."""

LBP_OVERRIDE_KEYS: dict[str, tuple[str, str]] = {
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

LBP_OVERRIDE_ITEM_TYPE: dict[str, type] = {
    "lengths": int,
    "units": str,
    "weights": int,
    "weighting": str,
}


# Flat CLI/sweep override key -> Python type for coercion.
# These target scalar fields of TaaConfig directly (not a nested LbpConfig).
TAA_OVERRIDE_TYPES: dict[str, type] = {
    "possession_mode": str,
    "possession_breadth_threshold": int,
}
