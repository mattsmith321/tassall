from __future__ import annotations

import argparse
import dataclasses
import itertools
import logging
import os
import re
import sys
from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any, get_type_hints

from tassall.config import AppConfigError, load_app_config
from tassall.contracts import (
    AppConfig,
    Model,
    PublishConfig,
    RunSpec,
    RunSummaryRecord,
    SiteRequest,
    VerifyBaseline,
)
from tassall.logging_setup import configure_logging
from tassall.model_store.lbp_override_keys import (
    LBP_OVERRIDE_ITEM_TYPE,
    LBP_OVERRIDE_KEYS,
    TAA_OVERRIDE_TYPES,
)
from tassall.model_store.lbp_weights import (
    WEIGHT_SYMBOLS,
    enumerate_ev_weights,
    is_weight_symbol,
)
from tassall.model_store.model_store import ModelError, ModelStore
from tassall.orchestrator import (
    Orchestrator,
    _open_file,
    _print_summary_block,
    _print_verify_block,
    parse_verify_baseline,
)
from tassall.presentation import web

# ---------------------------------------------------------------------------
# Type coercion for --set values
# ---------------------------------------------------------------------------

# Resolved type hints for Model — built once at module load.
# get_type_hints() resolves forward references and PEP 563 string annotations,
# which field.type alone cannot do under `from __future__ import annotations`.
_MODEL_FIELD_TYPES: dict[str, Any] = {}
_UNSET = object()
_EV_MARKER = "__EV__"
_LENGTHS_EV_MARKER = "__LENGTHS_EV__"
_LENGTHS_SET_MARKER = "__LENGTHS_SET__"
_LBP_WEIGHTING_FIELDS = frozenset(
    {
        "lbp_weighting",
        "possession_lbp_weighting",
        "offensive_lbp_weighting",
        "defensive_lbp_weighting",
    }
)
_SCALAR_ENUM_FIELDS = frozenset(
    {"source", "possession_mode", "trade_execution", *_LBP_WEIGHTING_FIELDS}
)
_CASE_NORMALIZED_ENUM_FIELDS = frozenset({"possession_mode", *_LBP_WEIGHTING_FIELDS})
# Concrete brace-set examples per scalar-enum field, for the "requires a brace
# set" diagnostic. Falls back to a generic placeholder for any unlisted field.
_SCALAR_ENUM_EXAMPLES: dict[str, str] = {
    "source": "TIINGO,PV",
    "possession_mode": "ABSOLUTE,BREADTH",
    "trade_execution": "signal_close,next_close",
    "lbp_weighting": "PERF,RANK",
    "possession_lbp_weighting": "PERF,RANK",
    "offensive_lbp_weighting": "PERF,RANK",
    "defensive_lbp_weighting": "PERF,RANK",
}


def _is_weight_alias(param: str) -> bool:
    """Return whether a flat LBP alias targets a weights field."""
    target = LBP_OVERRIDE_KEYS.get(param)
    return target is not None and target[1] == "weights"


def _coerce_weight_tokens(tokens: list[str]) -> str | list[int]:
    """Pass through one weight symbol or coerce an integer weight list."""
    if any(is_weight_symbol(token) for token in tokens):
        if len(tokens) != 1:
            raise ValueError("a weight symbol must be a single value")
        return tokens[0]
    return [int(token) for token in tokens]


def _model_field_types() -> dict[str, Any]:
    """
    Return a cached dict of Model field name → resolved Python type.

    Uses typing.get_type_hints() rather than field.type so that PEP 563
    string annotations (from `from __future__ import annotations`) are
    resolved correctly to actual type objects.
    """
    global _MODEL_FIELD_TYPES
    if not _MODEL_FIELD_TYPES:
        _MODEL_FIELD_TYPES = get_type_hints(Model)
        # INI label key until #378 makes name a Model field.
        _MODEL_FIELD_TYPES["name"] = str
    return _MODEL_FIELD_TYPES


def _unwrap_optional(hint: Any) -> tuple[Any, Any, Any]:
    """Normalise Optional[X] / X | None → (base_hint, origin, args)."""
    import types as _types

    origin = getattr(hint, "__origin__", None)
    args = getattr(hint, "__args__", ())
    if isinstance(hint, _types.UnionType):
        origin = _types.UnionType

    if origin is _types.UnionType or str(origin) in (
        "<class 'typing.Union'>",
        "typing.Union",
    ):
        non_none = [a for a in args if a is not type(None)]
        hint = non_none[0] if non_none else str
        origin = getattr(hint, "__origin__", None)
        args = getattr(hint, "__args__", ())

    return hint, origin, args


def _coerce_primitive(hint: Any, param: str, raw: str) -> Any:
    """Coerce date/float/int values, or return _UNSET for another type."""
    # date
    if hint is date:
        try:
            parts = raw.split("-")
            return date(int(parts[0]), int(parts[1]), int(parts[2]))
        except (ValueError, IndexError):
            raise ValueError(
                f"Cannot parse {raw!r} as a date for field {param!r}. "
                "Expected format: YYYY-MM-DD"
            )

    # float
    if hint is float:
        try:
            return float(raw)
        except ValueError:
            raise ValueError(f"Cannot parse {raw!r} as float for field {param!r}.")

    # int
    if hint is int:
        try:
            return int(raw)
        except ValueError:
            raise ValueError(f"Cannot parse {raw!r} as int for field {param!r}.")

    return _UNSET


def _split_ticker_tokens(raw: str) -> list[str]:
    """Split comma- or whitespace-separated ticker override values."""
    return [t.strip() for t in raw.replace(",", " ").split() if t.strip()]


def _coerce_scalar(hint: Any, origin: Any, args: Any, param: str, raw: str) -> Any:
    """Coerce `raw` to the base type described by (hint, origin, args)."""
    # list[TickerConfig] — return raw strings; resolved to TickerConfig
    # in _apply_overrides() using model.source (not available at parse time)
    from tassall.contracts import TickerConfig

    if origin is list and args and args[0] is TickerConfig:
        tokens = _split_ticker_tokens(raw)
        return tokens  # list[str] intentionally — not list[TickerConfig] yet

    # Single TickerConfig (risk_free_ticker, benchmark_ticker)
    # Return raw string; resolved in _apply_overrides()
    if hint is TickerConfig:
        return raw.strip()

    # list[int] and other list types
    if origin is list:
        item_type = args[0] if args else str
        return [item_type(v.strip()) for v in raw.split(",")]

    result = _coerce_primitive(hint, param, raw)
    if result is not _UNSET:
        return result

    # str and anything else — pass through as-is
    return raw


def _coerce_lbp_override(param: str, raw: str) -> Any:
    """Coerce one flat LBP projection override."""
    _, sub_field = LBP_OVERRIDE_KEYS[param]
    item_type = LBP_OVERRIDE_ITEM_TYPE[sub_field]
    tokens = [token for token in re.split(r"[,\s]+", raw.strip()) if token]
    if not tokens:
        raise ValueError(f"Cannot parse an empty list for LBP field {param!r}.")
    if sub_field == "weighting":
        if len(tokens) != 1:
            raise ValueError(
                f"LBP weighting override {param!r} requires a single value; "
                "use --sweep for multiple values."
            )
        return tokens[0]
    if sub_field == "weights":
        return _coerce_weight_tokens(tokens)
    return [item_type(token) for token in tokens]


def _coerce_taa_override(param: str, raw: str) -> Any:
    """Coerce one flat scalar TaaConfig projection override."""
    return TAA_OVERRIDE_TYPES[param](raw)


def _coerce_value(param: str, raw: str) -> Any:
    """
    Coerce a raw string value to the correct override type for `param`.

    Model fields use their resolved type hints. The sixteen flat LBP aliases use
    the shared LBP override grammar; weighting aliases remain scalar strings.
    Scalar TaaConfig projection aliases use their shared coercion types. Nested
    values are applied by the Orchestrator.

    Supported override types and their --set syntax:
      date             — "YYYY-MM-DD"           → date(YYYY, MM, DD)
      float            — "50000" or "50000.0"   → float
      int              — "2"                    → int
      str              — "ME"                   → str (no coercion needed)
      list[int]        — "3,6,12"              → [3, 6, 12]
      list[TickerConfig] — "VBMFX" or "VFINX VGTSX" or "VFINX,VGTSX"
                           Returns list[str] at parse time.
                           Resolved to list[TickerConfig] in _apply_overrides()
                           using model.source as the default source.
      TickerConfig     — "CASH" or "VFINX"
                         Returns str at parse time.
                         Resolved to TickerConfig in _apply_overrides().

    Args:
        param: Model field name (already underscore-normalised).
        raw:   Raw string value from the CLI.

    Returns:
        Value coerced to the field's declared type.

    Raises:
        ValueError: if the field is unknown or the value cannot be parsed.
    """
    if param in LBP_OVERRIDE_KEYS:
        return _coerce_lbp_override(param, raw)
    if param in TAA_OVERRIDE_TYPES:
        return _coerce_taa_override(param, raw)
    if param == "portfolio_weights":
        tokens = [token for token in re.split(r"[,\s]+", raw.strip()) if token]
        if not tokens:
            raise ValueError("portfolio_weights cannot be empty")
        return [int(token) for token in tokens]

    hints = _model_field_types()
    if param not in hints:
        valid = sorted(
            {f.name for f in dataclasses.fields(Model)}
            | set(LBP_OVERRIDE_KEYS)
            | set(TAA_OVERRIDE_TYPES)
            | {"portfolio_weights"}
        )
        raise ValueError(f"Unknown Model field: {param!r}. Valid fields: {valid}")

    hint, origin, args = _unwrap_optional(hints[param])
    return _coerce_scalar(hint, origin, args, param, raw)


def _parse_set_arg(arg: str) -> tuple[str, Any]:
    """
    Parse a single --set argument into a (param_name, coerced_value) tuple.

    Format: param_name=value
      param_name  — Model field name; hyphens normalised to underscores.
      value       — raw string, coerced to the field's declared type by
                    _coerce_value().

    Args:
        arg: Raw --set argument string, e.g. "start_date=1794-01-01" or
             "lbp_lengths=3,6,12".

    Returns:
        (param_name, coerced_value)

    Raises:
        ValueError: if '=' is missing, field is unknown, or value cannot
                    be coerced to the field type.

    Examples:
        >>> _parse_set_arg("start_date=1794-01-01")
        ('start_date', datetime.date(1794, 1, 1))
        >>> _parse_set_arg("start_balance=50000")
        ('start_balance', 50000.0)
        >>> _parse_set_arg("lbp_lengths=3,6,12")
        ('lbp_lengths', [3, 6, 12])
        >>> _parse_set_arg("trading_frequency=ME")
        ('trading_frequency', 'ME')
    """
    if "=" not in arg:
        raise ValueError(
            f"Invalid --set argument: {arg!r}. Expected format: param_name=value"
        )
    eq = arg.index("=")
    param = arg[:eq].strip().replace("-", "_")
    raw = arg[eq + 1 :]
    return param, _coerce_value(param, raw)


# ---------------------------------------------------------------------------
# Sweep parsing and expansion
# ---------------------------------------------------------------------------


def _parse_glob(s: str) -> list[int]:
    """
    Parse a single curl-style glob token into a list of integer values.

    Supported formats:
      [lo-hi]       — inclusive integer range, step 1
      [lo-hi:step]  — inclusive integer range with step
      {a,b,c,...}   — explicit comma-separated integer list

    Args:
        s: A single glob token string, e.g. "[1-12]", "[1-12:2]", "{1,3,6,12}".

    Returns:
        List of int values.

    Raises:
        ValueError: if the token does not match any supported format.

    Examples:
        >>> _parse_glob("[1-12]")
        [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
        >>> _parse_glob("[1-12:3]")
        [1, 4, 7, 10]
        >>> _parse_glob("{1,3,6,12}")
        [1, 3, 6, 12]
    """
    s = s.strip()

    # Explicit list: {a,b,c}
    m = re.fullmatch(r"\{([^}]+)\}", s)
    if m:
        return [int(v.strip()) for v in m.group(1).split(",")]

    # Range: [lo-hi] or [lo-hi:step]
    m = re.fullmatch(r"\[(\d+)-(\d+)(?::(\d+))?\]", s)
    if m:
        lo = int(m.group(1))
        hi = int(m.group(2))
        step = int(m.group(3)) if m.group(3) else 1
        return list(range(lo, hi + 1, step))

    raise ValueError(
        f"Unrecognised sweep glob token: {s!r}. "
        "Expected formats: [lo-hi], [lo-hi:step], or {a,b,c,...}"
    )


def _strictly_increasing_combos(pools: list[list[int]]) -> list[list[int]]:
    """Return the Cartesian product filtered to strictly-increasing tuples."""
    return [
        list(combo)
        for combo in itertools.product(*pools)
        if all(left < right for left, right in zip(combo, combo[1:]))
    ]


def _validate_lengths_ev_gap(
    gap: str,
    arg: str,
    *,
    require_separator: bool,
) -> None:
    """Require whitespace-only EV gaps and a separator between adjacent groups."""
    if "," in gap:
        raise ValueError(
            "EV length groups are space-separated, not comma-separated; use "
            f"EV([1-3] [4-6]), not EV([1-3],[4-6]); got {arg!r}"
        )
    if gap and not gap.isspace():
        raise ValueError(f"Unrecognised text in EV length pool: {arg!r}")
    if require_separator and not gap:
        raise ValueError(f"EV length groups must be whitespace-separated: {arg!r}")


def _parse_lengths_ev_sweep(body: str, arg: str) -> list[Any]:
    """Parse and enumerate one strict model-level LBP-length EV body."""
    if not body.strip():
        raise ValueError(f"EV length pool is empty in --sweep argument: {arg!r}")

    matches = list(re.finditer(r"\[[^\]]+\]|\{[^}]+\}", body))
    if not matches:
        raise ValueError(f"Unrecognised text in EV length pool: {arg!r}")

    _validate_lengths_ev_gap(body[: matches[0].start()], arg, require_separator=False)
    for left, right in zip(matches, matches[1:]):
        _validate_lengths_ev_gap(
            body[left.end() : right.start()], arg, require_separator=True
        )
    _validate_lengths_ev_gap(body[matches[-1].end() :], arg, require_separator=False)

    pools = [sorted(dict.fromkeys(_parse_glob(match.group(0)))) for match in matches]
    combos = _strictly_increasing_combos(pools)
    if not combos:
        raise ValueError(
            f"EV produced no strictly-increasing lbp_lengths combinations: {arg!r}"
        )
    return [(_LENGTHS_EV_MARKER, combos)]


def _parse_length_ev_if_present(
    param: str,
    raw: str,
    arg: str,
) -> list[Any] | None:
    """Parse a numeric-field length EV, or return None for ordinary syntax."""
    if not re.match(r"-*\s*EV\b", raw, flags=re.IGNORECASE):
        return None

    ev_match = re.fullmatch(r"(-?)EV\((.*)\)", raw, flags=re.IGNORECASE | re.DOTALL)
    if ev_match is None:
        raise ValueError(
            f"Malformed EV(...) argument: {arg!r}. Expected EV([lo-hi] [lo-hi] ...)."
        )
    if ev_match.group(1):
        raise ValueError("EV cannot be reversed")
    if param != "lbp_lengths":
        raise ValueError(
            f"EV length enumeration is supported only for lbp_lengths; got {param}"
        )
    return _parse_lengths_ev_sweep(ev_match.group(2), arg)


def _parse_lengths_set_sweep(body: str, arg: str) -> list[Any]:
    """Parse one explicit, uniform-arity model-level LBP-length tuple-set."""
    elements = [element.strip() for element in body.split(",")]
    if not any(elements):
        raise ValueError(
            f"lbp_lengths set must contain at least one non-blank tuple: {arg!r}"
        )

    variants: list[list[int]] = []
    for element in elements:
        if not element:
            raise ValueError(f"blank tuple in lbp_lengths set: {arg!r}")
        variant: list[int] = []
        for token in element.split():
            try:
                variant.append(int(token))
            except ValueError as exc:
                raise ValueError(
                    f"non-integer token {token!r} in lbp_lengths set: {arg!r}"
                ) from exc
        variants.append(variant)

    arities = sorted({len(variant) for variant in variants})
    if len(arities) > 1:
        left, right = arities[:2]
        raise ValueError(
            "lbp_lengths tuple-set must share one arity, but mixes "
            f"{left}-slot and {right}-slot tuples: {arg!r}"
        )
    return [(_LENGTHS_SET_MARKER, variants)]


def _parse_special_length_syntax(
    param: str,
    raw: str,
    arg: str,
) -> list[Any] | None:
    """Parse length EV or an explicit tuple-set, else return None."""
    length_ev_groups = _parse_length_ev_if_present(param, raw, arg)
    if length_ev_groups is not None:
        return length_ev_groups

    match = re.fullmatch(r"\{([^{}]*)\}", raw)
    if match is None:
        return None
    elements = [element.strip() for element in match.group(1).split(",")]
    if all(len(element.split()) <= 1 for element in elements):
        return None
    if param != "lbp_lengths":
        raise ValueError(
            f"explicit length tuple-set is supported only for lbp_lengths; got {param}"
        )
    return _parse_lengths_set_sweep(match.group(1), arg)


def _preexpanded_length_variants(groups: list[Any]) -> list[list[int]] | None:
    """Return final variants carried by either model-level length marker."""
    if len(groups) != 1:
        return None
    marker = groups[0]
    if (
        isinstance(marker, tuple)
        and len(marker) == 2
        and marker[0] in {_LENGTHS_EV_MARKER, _LENGTHS_SET_MARKER}
        and isinstance(marker[1], list)
    ):
        return marker[1]
    return None


def _is_length_set_groups(groups: list[Any]) -> bool:
    """Return whether groups carry explicit model-level length-set variants."""
    return (
        len(groups) == 1
        and isinstance(groups[0], tuple)
        and len(groups[0]) == 2
        and groups[0][0] == _LENGTHS_SET_MARKER
        and isinstance(groups[0][1], list)
    )


_TICKER_LIST_FIELD_NAMES = frozenset(
    {"tickers", "offensive_tickers", "defensive_tickers", "possession_tickers"}
)
_TICKER_SINGLE_FIELD_NAMES = frozenset(
    {"risk_free_ticker", "benchmark_ticker", "inflation_ticker"}
)


def _is_ticker_list_field(param: str) -> bool:
    return param in _TICKER_LIST_FIELD_NAMES


def _is_ticker_single_field(param: str) -> bool:
    return param in _TICKER_SINGLE_FIELD_NAMES


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    """Return unique string values in their first-seen order."""
    return list(dict.fromkeys(values))


def _powerset_nonempty(pool: list[str]) -> list[list[str]]:
    """Return every non-empty, unordered subset in stable combination order."""
    return [
        list(combo)
        for size in range(1, len(pool) + 1)
        for combo in itertools.combinations(pool, size)
    ]


def _parse_ticker_ev_pool(raw_pool: str, arg: str) -> list[str]:
    """Validate and dedupe the space-separated pool inside an EV(...) token."""
    if "," in raw_pool:
        raise ValueError(
            "EV pool is space-separated, not comma-separated; use "
            f"EV(SPY VEU), not EV(SPY,VEU); got {arg!r}"
        )
    pool = _dedupe_preserve_order(raw_pool.split())
    if not pool:
        raise ValueError(f"EV pool is empty in --sweep argument: {arg!r}")
    return pool


def _ticker_list_field_variants(
    param: str, elements: list[str], arg: str
) -> list[list[str]]:
    """Turn brace elements into multi-ticker variants; blanks only for possession."""
    if param != "possession_tickers" and any(not element for element in elements):
        raise ValueError(
            "Blank ticker sweep elements are allowed only for "
            f"possession_tickers; got {arg!r}"
        )
    return [element.split() for element in elements]


def _ticker_single_field_variants(
    param: str, elements: list[str], arg: str
) -> list[str]:
    """Turn brace elements into single-ticker variants; exactly one token each."""
    variants: list[str] = []
    for element in elements:
        tokens = element.split()
        if len(tokens) != 1:
            raise ValueError(
                f"Each {param} sweep element must contain exactly one ticker; "
                f"got {arg!r}"
            )
        variants.append(tokens[0])
    return variants


def _parse_ticker_brace_variants(param: str, body: str, arg: str) -> list[Any]:
    """Split a brace-set body into list-field or single-field ticker variants."""
    elements = [element.strip() for element in body.split(",")]
    if not any(elements):
        raise ValueError(
            f"Ticker sweep set must contain at least one non-blank element: {arg!r}"
        )
    if _is_ticker_list_field(param):
        return _ticker_list_field_variants(param, elements, arg)
    return _ticker_single_field_variants(param, elements, arg)


def _parse_ticker_sweep(param: str, raw: str, arg: str) -> list[Any]:
    """Parse brace-set or EV ticker sweep syntax into complete variants."""
    if re.fullmatch(r"-EV\(.*\)", raw, flags=re.IGNORECASE):
        raise ValueError("EV cannot be reversed")

    ev_match = re.fullmatch(r"EV\((.*)\)", raw, flags=re.IGNORECASE)
    if ev_match is not None:
        if _is_ticker_single_field(param):
            raise ValueError(
                "EV enumerates multi-ticker subsets; not valid for a "
                f"single-ticker field ({param})"
            )
        pool = _parse_ticker_ev_pool(ev_match.group(1), arg)
        return _powerset_nonempty(pool)

    match = re.fullmatch(r"\{(.*)\}", raw, flags=re.DOTALL)
    if match is None:
        raise ValueError(
            f"--sweep {param} requires a brace set (e.g. "
            f"{param}={{SPY VEU, SPY VXUS}}) or EV(...); got {arg!r}. "
            "Use --set for a single value."
        )
    return _parse_ticker_brace_variants(param, match.group(1), arg)


def _is_integer_token(value: str) -> bool:
    """Return whether a sweep-set token is an integer."""
    try:
        int(value)
    except ValueError:
        return False
    return True


def _weight_token_kind(token: str) -> str:
    """Classify a weight-set token as a symbol, integer, or unknown."""
    if is_weight_symbol(token):
        return "symbol"
    if _is_integer_token(token):
        return "integer"
    return "unknown"


def _parse_weight_symbol_set(raw: str) -> list[str] | None:
    """Parse a whole-brace symbol set, or return None for numeric grammar."""
    match = re.fullmatch(r"\{([^{}]+)\}", raw)
    if match is None:
        return None

    tokens = [token.strip() for token in match.group(1).split(",")]
    kinds = {_weight_token_kind(token) for token in tokens}
    if kinds == {"symbol"}:
        return [token.upper() for token in tokens]

    if kinds == {"symbol", "integer"}:
        raise ValueError("weight sweep set must be all symbols or all integers")

    if "unknown" in kinds:
        unknown = [token for token in tokens if _weight_token_kind(token) == "unknown"]
        valid = ", ".join(sorted(WEIGHT_SYMBOLS))
        raise ValueError(
            f"unknown weight symbol(s): {', '.join(unknown)}. Expected one of: {valid}"
        )
    return None


def _parse_weight_sweep(param: str, raw: str) -> list[Any] | None:
    """Parse EV or symbol-set syntax for one flat weights alias."""
    ev_match = re.fullmatch(r"(-?)EV\((\d+)\)", raw, flags=re.IGNORECASE)
    if ev_match is not None:
        if ev_match.group(1):
            raise ValueError("EV cannot be reversed")
        if param != "lbp_weights":
            raise ValueError("EV is supported only for lbp_weights")
        return [(_EV_MARKER, int(ev_match.group(2)))]
    return _parse_weight_symbol_set(raw)


def _parse_scalar_enum_sweep(param: str, raw: str, arg: str) -> list[str]:
    """Parse one strict brace-only scalar string set."""
    match = re.fullmatch(r"\{([^{}]*)\}", raw)
    if match is None:
        example = _SCALAR_ENUM_EXAMPLES.get(param, "VALUE1,VALUE2")
        raise ValueError(
            f"--sweep {param} requires a brace set, e.g. "
            f"{param}={{{example}}}; got {arg!r}. "
            "Use --set for a single value."
        )
    tokens = [token.strip() for token in match.group(1).split(",")]
    if not tokens or any(not token for token in tokens):
        raise ValueError(
            f"Empty or malformed {param} set in --sweep argument: {arg!r}."
        )
    if param in _CASE_NORMALIZED_ENUM_FIELDS:
        return [token.upper() for token in tokens]
    return tokens


def _parse_sweep_arg(arg: str) -> tuple[str, list[Any]]:
    """
    Parse a --sweep argument into a (param_name, values) tuple.

    For numeric fields: param_name=<glob> [<glob> ...]
      Each <glob> is a curl-style range or explicit list. Multiple globs produce
      groups whose Cartesian product generates list values.
        lbp_lengths=[1-3]         → [[1,2,3]]           (one group)
        lbp_lengths=[1-3] [1-3]  → [[1,2,3],[1,2,3]]   (9 combinations)
      Model-level lbp_lengths also accepts EV around the groups to enumerate
      strictly-increasing combinations, or an explicit uniform-arity tuple-set.
        lbp_lengths=EV([1-3] [1-3]) → [[1,2], [1,3], [2,3]] after normalization
        lbp_lengths={1 3 6,1 2 4} → [[1,3,6], [1,2,4]] after normalization
      A comma-only brace remains a legacy pool: {1,3,6} produces three arity-1
      variants, while {1 3 6} produces one arity-3 tuple.

    For ticker fields (tickers, the three universe fields, and single ticker
    references):
      List fields use brace sets whose comma-separated elements are variants;
      whitespace within an element forms one multi-ticker universe. List fields
      also accept EV(pool) to enumerate every non-empty subset of a
      space-separated pool. Only possession_tickers permits blank elements.
        offensive_tickers={SPY VEU,SPY VXUS}
          → [["SPY", "VEU"], ["SPY", "VXUS"]]
        possession_tickers={SPY,} → [["SPY"], []]
        offensive_tickers=EV(SPY VEU) → [["SPY"], ["VEU"], ["SPY", "VEU"]]
      Single ticker fields require a brace set with exactly one token per
      element and do not accept EV or blanks.

    For scalar enum fields:
      param_name={VALUE,VALUE,...}
      Source sweeps require a brace set; use --set for a single source.
        source={TIINGO,PV} → ["TIINGO", "PV"]

    Args:
        arg: Full --sweep argument string.

    Returns:
        (param_name, values), where ticker list fields return list[list[str]],
        ticker single fields return list[str], and numeric fields return grouped
        integer lists.

    Raises:
        ValueError: if the argument cannot be parsed.

    Examples:
        >>> _parse_sweep_arg("lbp_lengths=[1-3]")
        ('lbp_lengths', [[1, 2, 3]])
        >>> _parse_sweep_arg("lbp_lengths=EV([1-3] [1-3])")
        ('lbp_lengths', [('__LENGTHS_EV__', [[1, 2], [1, 3], [2, 3]])])
        >>> _parse_sweep_arg("lbp_lengths={1 3 6,1 2 4}")
        ('lbp_lengths', [('__LENGTHS_SET__', [[1, 3, 6], [1, 2, 4]])])
        >>> _parse_sweep_arg("offensive_tickers={SPY VEU,SPY VXUS}")
        ('offensive_tickers', [['SPY', 'VEU'], ['SPY', 'VXUS']])
    """
    eq = arg.index("=")
    param = arg[:eq].strip().replace("-", "_")
    raw = arg[eq + 1 :].strip()

    special = _parse_special_sweep(param, raw, arg)
    if special is not None:
        return special

    if param in _model_field_types() and not _is_scalar_int_sweep_field(param):
        raise ValueError(
            f"--sweep {param!r} is not sweepable via the numeric glob grammar; "
            "use --set for a single value."
        )

    return param, _parse_numeric_sweep(raw, arg)


def _parse_special_sweep(
    param: str,
    raw: str,
    arg: str,
) -> tuple[str, list[Any]] | None:
    """Dispatch non-generic sweep grammars before integer-glob parsing."""

    if param == "portfolio_weights":
        return param, _parse_portfolio_weight_sweep(raw)

    if _is_ticker_list_field(param) or _is_ticker_single_field(param):
        return param, _parse_ticker_sweep(param, raw, arg)

    if _is_weight_alias(param):
        weight_groups = _parse_weight_sweep(param, raw)
        if weight_groups is not None:
            return param, weight_groups

    if param in _SCALAR_ENUM_FIELDS:
        return param, _parse_scalar_enum_sweep(param, raw, arg)

    length_groups = _parse_special_length_syntax(param, raw, arg)
    if length_groups is not None:
        return param, length_groups
    return None


def _parse_portfolio_weight_sweep(raw: str) -> list[Any]:
    """Parse brace-separated complete PortfolioConfig weight vectors."""
    match = re.fullmatch(r"\{([^{}]+)\}", raw)
    if match is None:
        raise ValueError(
            "portfolio_weights sweep requires a brace set such as "
            "portfolio_weights={50 50,60 40}"
        )
    variants: list[list[int]] = []
    for element in match.group(1).split(","):
        tokens = element.split()
        if not tokens:
            raise ValueError("portfolio_weights sweep contains an empty variant")
        variants.append([int(token) for token in tokens])
    return variants


def _parse_numeric_sweep(raw: str, arg: str) -> list[Any]:
    """Parse the generic integer-glob sweep grammar."""
    glob_tokens = re.findall(r"\[[^\]]+\]|\{[^}]+\}", raw)
    if not glob_tokens:
        raise ValueError(
            f"No glob tokens found in --sweep argument: {arg!r}. "
            "Expected at least one [lo-hi] or {a,b,...} token after '='."
        )

    return [_parse_glob(token) for token in glob_tokens]


def _ev_step(groups: list[Any]) -> int | None:
    """Return the step carried by a weight-EV marker, if present."""
    if len(groups) != 1:
        return None
    marker = groups[0]
    if (
        isinstance(marker, tuple)
        and len(marker) == 2
        and marker[0] == _EV_MARKER
        and isinstance(marker[1], int)
    ):
        return marker[1]
    return None


def _parse_sweep_args(sweep_args: list[str]) -> list[tuple[str, list[Any]]]:
    """Parse sweep arguments and reject repeated flat weights aliases."""
    parsed = [_parse_sweep_arg(arg) for arg in sweep_args]
    weight_params = [param for param, _ in parsed if _is_weight_alias(param)]
    duplicates = sorted(
        param for param, count in Counter(weight_params).items() if count > 1
    )
    if duplicates:
        raise ValueError(
            "a weight alias may appear in at most one --sweep argument: "
            f"{', '.join(duplicates)}"
        )
    return parsed


def _normalize_sweep_groups(
    param: str,
    groups: list[Any],
    lbp_length_count: int | None,
) -> list[Any]:
    """Normalize one parameter's groups and expand EV before any product."""
    if (
        _is_ticker_list_field(param)
        or _is_ticker_single_field(param)
        or param == "portfolio_weights"
    ):
        return groups
    length_variants = _preexpanded_length_variants(groups)
    if length_variants is not None:
        return length_variants
    step = _ev_step(groups)
    if step is not None:
        if lbp_length_count is None:
            raise ValueError("EV expansion requires the model's LBP length count")
        return enumerate_ev_weights(step, lbp_length_count)
    if groups and isinstance(groups[0], str):
        return groups
    return [list(combo) for combo in itertools.product(*groups)]


def _normalize_sweep_combos(
    parsed: list[tuple[str, list[Any]]],
    lbp_length_count: int | None = None,
) -> list[tuple[str, list[Any]]]:
    """Normalize ticker, symbol, numeric, and EV values into parameter combos."""
    per_param_combos: list[tuple[str, list[Any]]] = []
    for param, groups in parsed:
        combos = _normalize_sweep_groups(param, groups, lbp_length_count)
        per_param_combos.append((param, combos))
    return per_param_combos


def _is_scalar_int_sweep_field(param: str) -> bool:
    """Return whether a sweep parameter targets a scalar integer field."""
    if TAA_OVERRIDE_TYPES.get(param) is int:
        return True
    hint = _model_field_types().get(param)
    return hint is not None and _unwrap_optional(hint)[0] is int


def _scalar_projection_override(param: str, value: Any) -> tuple[Any, str] | None:
    """Normalize one scalar projection sweep value, if `param` targets one."""
    if not _is_scalar_int_sweep_field(param):
        return None
    if not isinstance(value, list) or len(value) != 1:
        raise ValueError(
            f"Sweep field {param!r} is scalar and requires exactly one value per "
            f"combination; got {value!r}."
        )
    scalar = value[0]
    return scalar, f"{param}={scalar}"


def _sweep_override_and_label(param: str, value: Any) -> tuple[Any, str]:
    """Return a contract-shaped stored override and its variant label."""
    scalar_projection = _scalar_projection_override(param, value)
    if scalar_projection is not None:
        return scalar_projection
    if _is_ticker_list_field(param):
        label_value = "+".join(value) if value else "none"
        return value, f"{param}={label_value}"
    if isinstance(value, str):
        override = (
            value
            if (
                _is_weight_alias(param)
                or param in _SCALAR_ENUM_FIELDS
                or _is_ticker_single_field(param)
            )
            else [value]
        )
        return override, f"{param}={value}"
    label = f"{param}={value[0]}" if len(value) == 1 else f"{param}={value}"
    return value, label


def _build_sweep_spec(
    model_name: str,
    base: dict[str, Any],
    param_names: list[str],
    cross_combo: tuple[Any, ...],
) -> RunSpec:
    """Build one RunSpec from a cross-parameter sweep combination."""
    # Start from base_overrides; sweep overrides win on conflict.
    overrides: dict[str, Any] = dict(base)
    variant_parts: list[str] = []
    for param, value in zip(param_names, cross_combo, strict=True):
        override, label = _sweep_override_and_label(param, value)
        overrides[param] = override
        variant_parts.append(label)

    return RunSpec(
        model_name=model_name,
        overrides=overrides,
        variant=";".join(variant_parts),
    )


def _expand_sweeps(
    model_name: str,
    sweep_args: list[str],
    base_overrides: dict[str, Any] | None = None,
    lbp_length_count: int | None = None,
) -> list[RunSpec]:
    """
    Expand --sweep arguments into a flat list of RunSpec objects.

    Each RunSpec carries the model_name, a dict of overrides for one combination
    of swept parameter values merged with base_overrides, and a variant label.

    base_overrides (from --set) are applied to every RunSpec. Sweep overrides
    win on conflict with base_overrides (sweep is the variable; --set is fixed
    context — a conflict means the user swept a param they also tried to fix,
    which is unusual but defined: sweep wins).

    For no sweep args, returns a single RunSpec with only base_overrides applied
    and an empty variant label.

    Args:
        model_name:     Model name from the CLI.
        sweep_args:     List of raw --sweep argument strings.
        base_overrides: Fixed overrides from --set args. Applied to every
                        RunSpec. None is treated as empty dict.

    Returns:
        List of RunSpec, one per unique parameter combination.

    Examples:
        No sweep, no set:
            _expand_sweeps("TDM", []) → [RunSpec("TDM", {}, "")]

        No sweep, with --set start_date=1794-01-01:
            → [RunSpec("TDM", {"start_date": date(1794,1,1)}, "")]

        Single param [1-3] with --set start_date=1794-01-01:
            → 3 RunSpecs, each with start_date override + lbp_lengths=[1],[2],[3]
    """
    base = dict(base_overrides) if base_overrides else {}

    if not sweep_args:
        return [RunSpec(model_name=model_name, overrides=base)]

    parsed = _parse_sweep_args(sweep_args)
    return _expand_parsed_sweeps(
        model_name,
        parsed,
        base,
        lbp_length_count,
    )


def _expand_parsed_sweeps(
    model_name: str,
    parsed: list[tuple[str, list[Any]]],
    base: dict[str, Any],
    lbp_length_count: int | None,
) -> list[RunSpec]:
    """Expand already-parsed sweeps into RunSpecs."""
    per_param_combos = _normalize_sweep_combos(parsed, lbp_length_count)

    param_names = [p for p, _ in per_param_combos]
    param_combo_lists = [combos for _, combos in per_param_combos]

    specs: list[RunSpec] = []
    for cross_combo in itertools.product(*param_combo_lists):
        specs.append(
            _build_sweep_spec(
                model_name,
                base,
                param_names,
                cross_combo,
            )
        )

    return specs


# ---------------------------------------------------------------------------
# Target resolution — bare name / filename / file:section grammar
# ---------------------------------------------------------------------------
#
# RunSpec and Orchestrator are not modified by this feature (see
# docs/specs/2026-07-16-feat-multi-section-model-store.md). Since
# Orchestrator.run_batch() loads each RunSpec via the unchanged
# `model_store.load(spec.model_name, config_dir=...)`, a resolved
# (file_path, section_name) pair is encoded into RunSpec.model_name as the
# unambiguous "file.ini:SECTION" explicit form — this guarantees the
# Orchestrator's own load() resolves to exactly one match. The human-friendly
# section name and source file are preserved separately for --dry-run display
# via _file_label(), and — when the same section name resolves more than once
# in a batch — folded into the summary's Model column via RunSpec.display_name
# as "NAME (file.ini)". RunSpec.variant is reserved for sweep labels only.


def _resolve_targets(
    models: list[str],
    all_flag: bool,
    store: ModelStore,
    config_dir: Path | None,
    with_excluded: bool,
) -> list[tuple[Path, str]]:
    """
    Resolve CLI positional targets (or --all) to (file_path, section_name)
    pairs via ModelStore's bare-name / filename / file:section grammar.
    """
    if all_flag:
        return store.resolve_all(
            config_dir=config_dir,
            with_excluded=with_excluded,
        )

    resolved: list[tuple[Path, str]] = []
    for target in models:
        resolved.extend(
            store.resolve(
                target,
                config_dir=config_dir,
                with_excluded=with_excluded,
            )
        )
    return resolved


def _resolve_verify_targets(
    models: list[str],
    all_flag: bool,
    store: ModelStore,
    config_dir: Path | None,
) -> list[tuple[Path, str, bool]]:
    """Resolve targets while retaining CLI-local explicit/expanded provenance.

    Verify resolution always includes status:excluded models
    (with_excluded=True): the `verify:` baseline is itself the opt-in gate, so a
    baselined-but-excluded model (e.g. a PV cross-check kept out of normal --all
    runs) must still be checked, and a non-baselined excluded model is silently
    skipped anyway. `status` filters normal batch runs; a verify run is not one.
    """
    if all_flag:
        return [
            (file_path, section_name, False)
            for file_path, section_name in store.resolve_all(
                config_dir=config_dir,
                with_excluded=True,
            )
        ]

    resolved: list[tuple[Path, str, bool]] = []
    for target in models:
        explicit = not target.strip().lower().endswith(".ini")
        resolved.extend(
            (file_path, section_name, explicit)
            for file_path, section_name in store.resolve(
                target,
                config_dir=config_dir,
                with_excluded=True,
            )
        )
    return resolved


def _check_sweep_restriction(
    sweep_args: list[str], resolved: list[tuple[Path, str]]
) -> None:
    """
    --sweep requires the resolved target set to contain exactly one model,
    regardless of *why* there were multiple targets (ambiguous bare name,
    filename expansion, or --all).
    """
    if sweep_args and len(resolved) != 1:
        raise ValueError(
            "--sweep requires exactly one resolved model. "
            "Use file.ini:SECTION to disambiguate or target a single model."
        )


def _auto_open_per_model(
    args: argparse.Namespace,
    resolved: list[tuple[Path, str]],
) -> bool:
    """Return whether per-model workbooks should auto-open for this CLI run."""
    if args.all or args.sweep:
        return False
    if any(target.strip().lower().endswith(".ini") for target in args.models):
        return False
    return len(resolved) == len(args.models)


def _encode_target(file_path: Path, section_name: str) -> str:
    """Encode a resolved (file_path, section_name) pair as an explicit
    'file.ini:SECTION' token — always unambiguous to ModelStore.resolve()."""
    return f"{file_path.as_posix()}:{section_name}"


def _file_label(file_path: Path) -> str:
    """Short, human-readable source-file label for disambiguation in output."""
    return file_path.name


def _print_dry_run(rows: list[tuple[str, str, str]]) -> None:
    """
    Print the resolved run list without executing anything.

    rows: list of (section_name, file_label, variant) tuples.
    """
    print("=== Dry Run - Resolved Models ===")
    for section_name, file_label, variant in rows:
        label = f"{section_name} [{file_label}]"
        if variant:
            label += f" ({variant})"
        print(label)
    print(f"\n{len(rows)} run(s) would be executed.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _env_truthy(value: object | None) -> bool:
    """Return whether an environment value enables its boolean setting."""
    if value is None:
        return False
    return str(value).strip().lower() not in {"", "0", "false", "no", "off"}


def _resolve_log_level(
    debug_flag: bool,
    info_flag: bool,
    env: Mapping[str, str],
    config_default: str = "quiet",
) -> int:
    """Resolve the CLI logging level without mutating global logging state."""
    if debug_flag or _env_truthy(env.get("TASSALL_DEBUG")):
        return logging.DEBUG
    if info_flag:
        return logging.INFO
    return {
        "quiet": logging.WARNING,
        "info": logging.INFO,
        "debug": logging.DEBUG,
    }.get(config_default, logging.WARNING)


def _resolve_workers(cli_workers: int | None, config_workers: int | None) -> int:
    """Resolve CLI, app-config, and automatic worker precedence."""
    if cli_workers is not None:
        if cli_workers < 1:
            raise ValueError("--workers must be a positive integer")
        resolved = cli_workers
    elif config_workers is not None:
        resolved = config_workers
    else:
        resolved = max(1, (os.cpu_count() or 1) // 2)
    return min(resolved, 61) if sys.platform == "win32" else resolved


def _validate_main_args(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> None:
    """Validate top-level mode combinations before any model is loaded."""
    if args.publish:
        _validate_publish_args(args, parser)
        return
    if args.verify:
        if args.set_args:
            parser.error("Cannot combine --verify with --set.")
        if args.sweep:
            parser.error("Cannot combine --verify with --sweep.")
        if args.dry_run:
            parser.error("Cannot combine --verify with --dry-run.")
        if args.workers is not None:
            parser.error("Cannot combine --verify with --workers.")
    if args.all:
        if args.models:
            parser.error("Cannot combine explicit target(s) with --all.")
    elif not args.models:
        parser.error(
            "Specify at least one model/file/file:section target, or use --all."
        )


def _create_orchestrator(
    args: argparse.Namespace, app_config: AppConfig
) -> Orchestrator:
    """Construct the orchestrator from edge-loaded application settings."""
    return Orchestrator(
        cache_dir=app_config.cache_dir,
        force_refresh=args.force_refresh,
        max_cache_age_hours=app_config.cache_max_age_hours,
        config_dir=app_config.config_dir,
        data_dir=app_config.data_dir,
        timestamp_format=app_config.timestamp_format,
    )


def _prepare_verify_checks(
    resolved: list[tuple[Path, str, bool]],
    store: ModelStore,
) -> tuple[list[tuple[RunSpec, VerifyBaseline]], list[str]]:
    """Read raw baselines, parse, and partition resolved verification targets.

    Partitioning reads only the trimmed, unparsed `verify:` metadata (no model
    hydration), so a target without a baseline — or one that would fail to
    hydrate for unrelated reasons — never aborts the run; verified models are
    hydrated once, by run_batch.
    """
    name_counts = Counter(section.lower() for _, section, _ in resolved)
    raw_verify = store.raw_verify_values(
        [(file_path, section_name) for file_path, section_name, _ in resolved]
    )
    checks: list[tuple[RunSpec, VerifyBaseline]] = []
    notes: list[str] = []
    for file_path, section_name, explicit in resolved:
        display_name = (
            f"{section_name} ({file_path.name})"
            if name_counts[section_name.lower()] > 1
            else ""
        )
        raw = raw_verify[(file_path, section_name)]
        if not raw:
            if explicit:
                notes.append(
                    f"{display_name or section_name}: no verify: line, nothing to check"
                )
            continue
        try:
            baseline = parse_verify_baseline(raw)
        except ValueError as exc:
            raise ValueError(f"Model '{display_name or section_name}': {exc}") from exc
        checks.append(
            (
                RunSpec(
                    model_name=_encode_target(file_path, section_name),
                    overrides={
                        "start_date": baseline.start_date,
                        "end_date": baseline.end_date,
                        "start_balance": baseline.start_balance,
                    },
                    display_name=display_name,
                ),
                baseline,
            )
        )
    return checks, notes


def _run_verify_mode(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    store: ModelStore,
    app_config: AppConfig,
) -> None:
    """Resolve, partition, execute, and render one CLI verification run."""
    try:
        resolved = _resolve_verify_targets(
            args.models,
            args.all,
            store,
            args.config_dir,
        )
        if not resolved:
            parser.error("No models resolved for the given target(s).")
        checks, notes = _prepare_verify_checks(resolved, store)
    except (ModelError, ValueError) as exc:
        parser.error(str(exc))

    for note in notes:
        print(note)
    if not checks:
        _print_verify_block([])
        return

    orchestrator = _create_orchestrator(args, app_config)
    results = orchestrator.run_verify(
        checks=checks,
        config_dir=args.config_dir,
        excel_dump=args.excel_dump,
        excel_results=args.excel_results or args.excel_results_with_assets,
        excel_assets=args.excel_results_with_assets,
        excel_summary=args.excel_summary,
        output_dir=app_config.output_dir,
        open_per_model=_auto_open_per_model(
            args,
            [(file_path, section) for file_path, section, _ in resolved],
        ),
        open_summary=True,
    )
    _print_verify_block(results)
    if any(not result.passed for result in results):
        sys.exit(1)


def _collect_base_overrides(
    set_args: list[str],
    parser: argparse.ArgumentParser,
) -> dict[str, Any]:
    """Parse fixed --set overrides, reporting user errors through argparse."""
    base_overrides: dict[str, Any] = {}
    for set_arg in set_args:
        try:
            param, value = _parse_set_arg(set_arg)
            base_overrides[param] = value
        except ValueError as e:
            parser.error(str(e))
    return base_overrides


def _has_ev_sweep(parsed: list[tuple[str, list[Any]]]) -> bool:
    """Return whether parsed sweeps contain model-level weight EV."""
    return any(
        param == "lbp_weights" and _ev_step(groups) is not None
        for param, groups in parsed
    )


def _preflight_source(
    parsed: list[tuple[str, list[Any]]],
    base_overrides: dict[str, Any],
) -> str | None:
    """Return one effective source for source-dependent EV preflight hydration."""
    source = base_overrides.get("source")
    if isinstance(source, str):
        return source
    for param, values in parsed:
        if param == "source" and values:
            value = values[0]
            return value if isinstance(value, str) else None
    return None


def _length_set_arity_for_weight_ev(
    parsed: list[tuple[str, list[Any]]],
    base_overrides: dict[str, Any],
) -> int | None:
    """Return tuple-set arity only when it is the sole LBP-length override."""
    if "lbp_lengths" in base_overrides:
        return None
    length_sweeps = [groups for param, groups in parsed if param == "lbp_lengths"]
    if len(length_sweeps) != 1 or not _is_length_set_groups(length_sweeps[0]):
        return None
    variants = _preexpanded_length_variants(length_sweeps[0])
    assert variants
    return len(variants[0])


def _lbp_length_count_for_ev(
    parsed: list[tuple[str, list[Any]]],
    base_overrides: dict[str, Any],
    store: ModelStore,
    file_path: Path,
    section_name: str,
    config_dir: Path | None = None,
) -> int | None:
    """Return the effective LBP arity needed only for weight EV."""
    if not _has_ev_sweep(parsed):
        return None
    set_arity = _length_set_arity_for_weight_ev(parsed, base_overrides)
    if set_arity is not None:
        return set_arity
    if "lbp_lengths" in base_overrides or any(
        param == "lbp_lengths" for param, _ in parsed
    ):
        raise ValueError("EV cannot be combined with an lbp_lengths override")

    model = store.load_section(
        file_path,
        section_name,
        source_override=_preflight_source(parsed, base_overrides),
        config_dir=config_dir,
    )
    if model.taa_config is None or model.taa_config.default_lbp is None:
        raise ModelError(
            f"Model '{model.key}' has no default LBP config required by EV"
        )
    return len(model.taa_config.default_lbp.lengths)


def _build_run_specs(
    args: argparse.Namespace,
    resolved: list[tuple[Path, str]],
    base_overrides: dict[str, Any],
    parser: argparse.ArgumentParser,
    store: ModelStore,
) -> tuple[list[RunSpec], list[tuple[str, str, str]]]:
    """Build executable RunSpecs and their dry-run display rows."""
    all_specs: list[RunSpec] = []
    display_rows: list[tuple[str, str, str]] = []

    if args.sweep:
        file_path, section_name = resolved[0]
        model_name = _encode_target(file_path, section_name)
        try:
            parsed = _parse_sweep_args(args.sweep)
            lbp_length_count = _lbp_length_count_for_ev(
                parsed,
                base_overrides,
                store,
                file_path,
                section_name,
                config_dir=args.config_dir,
            )
            specs = _expand_parsed_sweeps(
                model_name,
                parsed,
                dict(base_overrides),
                lbp_length_count,
            )
        except (ModelError, ValueError) as e:
            parser.error(str(e))
        all_specs.extend(specs)
        for spec in specs:
            display_rows.append((section_name, _file_label(file_path), spec.variant))
    else:
        # Variant stays empty for non-sweep runs — it is a sweep-permutation
        # label only. When the same section name appears more than once in
        # the resolved set (ambiguous bare name, or the same name in multiple
        # files under --all), the source file is folded into the summary's
        # Model column via RunSpec.display_name: "NAME (file.ini)".
        name_counts = Counter(sec.lower() for _, sec in resolved)
        for file_path, section_name in resolved:
            model_name = _encode_target(file_path, section_name)
            # Short filename only (Path.name) — never a path fragment, and
            # only when the same section name resolved in 2+ files.
            display_name = (
                f"{section_name} ({file_path.name})"
                if name_counts[section_name.lower()] > 1
                else ""
            )
            spec = RunSpec(
                model_name=model_name,
                overrides=dict(base_overrides),
                display_name=display_name,
            )
            all_specs.append(spec)
            display_rows.append((section_name, _file_label(file_path), ""))

    return all_specs, display_rows


def _validate_publish_args(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> None:
    conflicts = [
        (args.models, "positional targets"),
        (args.sweep, "--sweep"),
        (args.set_args, "--set (use [publish] set in tassall.toml)"),
        (args.verify, "--verify"),
        (args.with_excluded, "--with-excluded"),
    ]
    for present, flag in conflicts:
        if present:
            parser.error(f"Cannot combine --publish with {flag}.")


def _publish_specs(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    store: ModelStore,
    app: AppConfig,
) -> tuple[list[RunSpec], list[tuple[str, str, str]], tuple[tuple[str, str, str], ...]]:
    overrides = _collect_base_overrides(list(app.publish.set_overrides), parser)
    forbidden = overrides.keys() & {
        "key",
        "name",
        "title",
        "family",
        "warmup_days",
        "open_run",
    }
    if forbidden:
        parser.error(f"[publish] set cannot override {', '.join(sorted(forbidden))}")
    resolved = _resolve_targets([], True, store, args.config_dir, False)
    if not resolved:
        parser.error("No models resolved for the given target(s).")
    specs, rows = _build_run_specs(args, resolved, overrides, parser, store)
    identities = []
    for spec, (path, section) in zip(specs, resolved, strict=True):
        spec.display_name = spec.display_name or section
        identities.append((str(path.resolve()), section, spec.display_name))
    return specs, rows, tuple(identities)


def _publish_plan(app: AppConfig, site: SiteRequest, pages: tuple[str, ...]) -> None:
    print(f"Build folder: {site.build_dir}")
    print(f"Destination: {app.publish.destination or 'none configured'}")
    print(f"Overrides: {', '.join(app.publish.set_overrides) or 'none'}")
    folder = app.publish.pages_dir
    print(
        f"Pages: {str(folder) + ' (' + str(len(pages)) + ' pages)' if folder else 'none'}"
    )
    print(f"Trading: {', '.join(app.publish.trading) or 'none'}")


def _publish_copy(site: SiteRequest, publish: PublishConfig) -> bool:
    if publish.destination is None:
        return True
    try:
        web.publish_site(site.build_dir, publish.destination, publish.pages_dir)
    except web.CopyRefused as exc:
        print(f"Site NOT published: {exc}")
        return False
    except OSError as exc:
        print(
            f"Site NOT fully published: copying to {publish.destination} failed ({exc})."
        )
        print("The local site is complete. Run publish again to finish the copy.")
        return False
    print(f"Site published: {publish.destination}")
    return True


def _finish_publish(
    site: SiteRequest, publish: PublishConfig, records: list[RunSummaryRecord]
) -> None:
    web.assemble_site(site, records, publish.trading)
    failed = [r.model_name for r in records if r.failed]
    reports = len(records) - len(failed)
    detail = f", {len(failed)} failed: {', '.join(failed)}" if failed else ""
    print(f"Site built: {site.build_dir} ({reports} reports{detail})")
    if failed:
        print(
            f"Site NOT published: the destination was left untouched because {len(failed)} model(s) failed."
        )
        success = False
    else:
        success = _publish_copy(site, publish)
    if not success:
        # A failed publish opens nothing, so an open tab means the site was
        # updated (#364).
        sys.exit(1)
    # Open the copy readers see. The local build opens only when no
    # destination is configured, because then it is the only site.
    _open_file((publish.destination or site.build_dir) / "index.html")


def _site_run_label(started: datetime) -> str:
    """Word the report site's run label from the run's local start time.

    ``started`` is an aware datetime in the build machine's zone. The zone is
    named as the operating system reports it (#363).
    """
    hour = started.hour % 12 or 12
    half = "AM" if started.hour < 12 else "PM"
    return (
        f"{started:%B} {started.day}, {started.year} at "
        f"{hour}:{started:%M} {half} {started.tzname()}"
    )


def _run_publish_mode(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    store: ModelStore,
    app: AppConfig,
) -> None:
    start = datetime.now().astimezone()
    publish = app.publish
    build = app.output_dir / "site"
    try:
        specs, rows, identities = _publish_specs(args, parser, store, app)
        web.check_roots(build, publish.destination, publish.pages_dir)
        pages = web.discover_pages(publish.pages_dir)
        nav = web.navigation(pages)
        site = SiteRequest(
            build,
            _site_run_label(start),
            identities,
            nav,
            dict(nav)["Models"],
        )
        web.validate_models([spec.display_name for spec in specs], publish.trading)
        workers = _resolve_workers(args.workers, app.batch_workers)
        if args.dry_run:
            _print_dry_run(rows)
            _publish_plan(app, site, pages)
            return
        web.prepare_build(build, publish.destination, publish.pages_dir)
        web.write_pages(site, publish.pages_dir, pages)
    except (ModelError, ValueError, OSError) as exc:
        parser.error(str(exc))
    records = _create_orchestrator(args, app).run_batch(
        runs=specs,
        config_dir=args.config_dir,
        excel_dump=args.excel_dump,
        excel_results=args.excel_results or args.excel_results_with_assets,
        excel_assets=args.excel_results_with_assets,
        excel_summary=args.excel_summary,
        output_dir=app.output_dir,
        open_per_model=False,
        # Publish never opens Excel. A summary workbook is still written (#364).
        open_summary=False,
        workers=workers,
        site=site,
    )
    _print_summary_block(records)
    _finish_publish(site, publish, records)


def main() -> None:

    parser = argparse.ArgumentParser(
        description="TASSALL backtesting engine",
        epilog=(
            "Examples:\n"
            "  tassall TDM\n"
            "  tassall TDM ADM\n"
            "  tassall assets.ini\n"
            "  tassall assets.ini:VFINX\n"
            "  tassall --all --dry-run\n"
            "  tassall --all --with-excluded --dry-run\n"
            "  tassall TDM --verify\n"
            "  tassall TDM --set start_date=1872-01-01\n"
            "  tassall TDM --set start_date=1872-01-01 --set start_balance=50000\n"
            "  tassall TDM --set lbp_lengths=3,6,12 --set lbp_units=M,M,M\n"
            "              --set lbp_weights=50,30,20\n"
            "  tassall TDM --set lbp_weights=EQ\n"
            "  tassall TDM --set lbp_weighting=RANK\n"
            "  tassall TDM --set possession_lbp_lengths=6\n"
            "  tassall TDM --sweep lbp_lengths=[1-12]\n"
            '  tassall TDM --sweep "num_assets={1,2,3}"\n'
            "  tassall TDM --sweep source={TIINGO,PV}\n"
            '  tassall TDM --sweep "lbp_weighting={PERF,RANK}"\n'
            "  tassall TDM --sweep lbp_weights={EX,-EX,KW,-KW}\n"
            "  tassall TDM --sweep lbp_weights=EV(25)\n"
            '  tassall TDM --sweep "lbp_lengths=EV([1-12] [1-12])"\n'
            '  tassall TDM --sweep "lbp_lengths={1 3 6,3 6 9}" '
            "--sweep lbp_weights=EV(25)\n"
            '  tassall TDM --sweep "offensive_tickers={SPY VEU,SPY VXUS}"\n'
            '  tassall TDM --sweep "possession_tickers={SPY,}"\n'
            '  tassall TDM --sweep "offensive_tickers=EV(SPY VEU VTI)"\n'
            "  tassall TDM --sweep lbp_lengths=[1-12] --set start_date=1872-01-01\n"
            "\n"
            "Target grammar:\n"
            "  NAME              bare section name - ambiguous matches across\n"
            "                    files all run, each tagged with its source file\n"
            "  file.ini          every non-excluded section in that file\n"
            "                    (--with-excluded restores the full file)\n"
            "  file.ini:SECTION  exactly one model, unambiguous\n"
            "\n"
            "--sweep requires the resolved target set to contain exactly one\n"
            "model - use file.ini:SECTION to disambiguate if needed.\n"
            "\n"
            "--sweep glob formats:\n"
            "  [lo-hi]       inclusive integer range, step 1\n"
            "  [lo-hi:step]  inclusive integer range with step\n"
            "  {a,b,c}       explicit integer value list\n"
            "  {t1, t2, ...} explicit lbp_lengths tuple set; spaces within, "
            "commas between\n"
            "  source={A,B}  source-key set; use --set for one source\n"
            "  lbp_weighting={PERF,RANK} scalar weighting enum set\n"
            "  {EQ,EX,...}   LBP weight-symbol set\n"
            "                Prefix a symbol with - to reverse it (e.g. -EX).\n"
            "  FIELD={A B,C} ticker-list variants; spaces join one universe\n"
            "                possession_tickers alone permits a blank element\n"
            "  FIELD={A,B}   single-ticker variants; no blanks or multi-ticker\n"
            "  EV(A B C)     all non-empty ticker-list subsets (unordered)\n"
            "  EV([lo-hi] ...) strictly-increasing lbp_lengths combinations\n"
            "  EV(x)         all model-level LBP weight distributions; every slot\n"
            "                stays non-zero; x is 5, 10, 20, or 25\n"
            "                EV cannot be reversed.\n"
            "                Cannot combine with an lbp_lengths override except\n"
            "                a sole uniform-arity explicit tuple-set.\n"
            "\n"
            "--set value formats:\n"
            "  date          YYYY-MM-DD  (e.g. start_date=1872-01-01)\n"
            "  float         50000       (e.g. start_balance=50000)\n"
            "  int           2           (e.g. num_assets=2)\n"
            "  str           ME          (e.g. trading_frequency=ME)\n"
            "  list[int]     3,6,12      (LBP counts/weights must stay valid)\n"
            "  list[str]     M,M,M       (e.g. lbp_units=M,M,M)\n"
            "  weight symbol EQ          (also EX, LL, LS, KW, BC, UC, or FL; "
            "prefix - to reverse)\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "models",
        nargs="*",
        help="Model target(s): bare NAME, file.ini, or file.ini:SECTION",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run every non-excluded model in every scanned config file",
    )
    parser.add_argument(
        "--with-excluded",
        action="store_true",
        help=(
            "Include status: excluded models in implicit batch runs "
            "(--all, filename expansion); explicitly-named targets always "
            "run regardless"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Resolve and print the run list without executing",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run models against their pinned verify: baselines",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        help="Directory to search for model INI files",
    )
    parser.add_argument(
        "--force-refresh", action="store_true", help="Bypass market data cache"
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help=(
            "Worker processes for the batch loop. 1 = serial. "
            "Default: half the CPU count (min 1), capped at the platform limit."
        ),
    )
    parser.add_argument(
        "--debug", action="store_true", help="Enable DEBUG level logging"
    )
    parser.add_argument("--info", action="store_true", help="Enable INFO level logging")
    parser.add_argument(
        "--excel-dump",
        action="store_true",
        help="Write raw layer DataFrames to Excel for debugging "
        "(outputs/{model}_Results_{timestamp}_Debug.xlsx). Auto-opens for "
        "single or individually named model runs",
    )
    parser.add_argument(
        "--excel-results",
        action="store_true",
        help="Write formatted presentation Excel output "
        "(outputs/{model}_Results_{timestamp}.xlsx). Auto-opens for single "
        "or individually named model runs",
    )
    parser.add_argument(
        "--excel-results-with-assets",
        action="store_true",
        help="As --excel-results, plus one performance tab per asset in the "
        "model's universes (omitted by default to keep the workbook small). "
        "Implies --excel-results",
    )
    parser.add_argument(
        "--excel-summary",
        action="store_true",
        help="Write one consolidated summary workbook for "
        "the whole batch, one row per run "
        "(outputs/{batch_run_id}_Summary.xlsx). Always auto-opens, "
        "except under --publish. "
        "Auto-enabled for batches of 50+ runs, replacing the inline "
        "Run Summary block",
    )
    parser.add_argument(
        "--sweep",
        action="append",
        default=[],
        metavar="PARAM=GLOB [GLOB ...]",
        help=(
            "Sweep a model parameter over a range of values. "
            "Format: param_name=<glob> [<glob> ...] where glob is [lo-hi], "
            "[lo-hi:step], or {a,b,c}. Repeatable for multi-param sweeps. "
            "Weight aliases also accept {EQ,EX,...}; prefix a symbol with - "
            "to reverse it. lbp_weights accepts EV(x), which cannot be reversed. "
            "lbp_lengths accepts EV([glob] [glob] ...) for strictly-increasing "
            "combinations and explicit brace tuple-sets such as {1 3 6,3 6 9}; "
            "both forms are model-level only. A sole uniform-arity tuple-set may "
            "combine with lbp_weights=EV(x). "
            "Source accepts a brace set such as source={TIINGO,PV}. "
            "Ticker fields require brace sets; list fields group whitespace-"
            "separated tickers within each comma-separated variant. Only "
            "possession_tickers accepts a blank variant. Ticker list fields "
            "also accept EV(A B C) for all non-empty subsets. Bare ticker "
            "sweeps are rejected; use --set for one value. "
            "Other lbp_lengths overrides cannot combine with weight EV. "
            "Requires the resolved target set to contain exactly one model. "
            "Example: --sweep lbp_lengths=[1-12]"
        ),
    )
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="PARAM=VALUE",
        dest="set_args",
        help=(
            "Override a single model parameter for all runs in this batch. "
            "Format: param_name=value. Repeatable. "
            "Value is coerced to the field's declared type. "
            "Examples: --set start_date=1872-01-01  --set start_balance=50000  "
            "--set possession_lbp_lengths=6  --set lbp_weights=-EX  "
            "--set lbp_weighting=RANK"
        ),
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Build and publish the static report site",
    )
    args = parser.parse_args()

    try:
        app_config = load_app_config()
    except AppConfigError as exc:
        parser.error(str(exc))

    configure_logging(
        _resolve_log_level(
            args.debug,
            args.info,
            os.environ,
            app_config.default_log_level,
        )
    )

    _validate_main_args(args, parser)

    store = ModelStore(
        config_dir=app_config.config_dir,
    )
    if args.publish:
        _run_publish_mode(args, parser, store, app_config)
        return
    if args.verify:
        _run_verify_mode(args, parser, store, app_config)
        return

    # Parse --set args into base_overrides (applied to every run in the batch).
    base_overrides = _collect_base_overrides(args.set_args, parser)
    try:
        resolved = _resolve_targets(
            args.models,
            args.all,
            store,
            args.config_dir,
            args.with_excluded,
        )
    except ModelError as e:
        parser.error(str(e))

    if not resolved:
        parser.error("No models resolved for the given target(s).")

    try:
        _check_sweep_restriction(args.sweep, resolved)
    except ValueError as e:
        parser.error(str(e))

    # Build RunSpec list. --sweep is only reachable with exactly one resolved
    # target (enforced above); otherwise build one RunSpec per resolved
    # target, tagging variant with the source file when there is more than
    # one (ambiguous bare name / filename expansion / --all).
    all_specs, display_rows = _build_run_specs(
        args,
        resolved,
        base_overrides,
        parser,
        store,
    )

    if args.dry_run:
        _print_dry_run(display_rows)
        return

    orchestrator = _create_orchestrator(args, app_config)
    try:
        workers = _resolve_workers(args.workers, app_config.batch_workers)
    except ValueError as exc:
        parser.error(str(exc))
    records = orchestrator.run_batch(
        runs=all_specs,
        config_dir=args.config_dir,
        excel_dump=args.excel_dump,
        excel_results=args.excel_results or args.excel_results_with_assets,
        excel_assets=args.excel_results_with_assets,
        excel_summary=args.excel_summary,
        output_dir=app_config.output_dir,
        open_per_model=_auto_open_per_model(args, resolved),
        open_summary=True,
        workers=workers,
    )

    _print_summary_block(records)


if __name__ == "__main__":
    main()
