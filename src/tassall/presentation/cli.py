from __future__ import annotations

import argparse
import dataclasses
import itertools
import logging
import os
import re
from datetime import date
from pathlib import Path
from typing import Any, get_type_hints

from tassall.contracts import Model, RunSpec
from tassall.orchestrator import Orchestrator, _print_summary_block


class CliPresenter:
    """Renders backtest results to the console. Zero computation.

    Receives: BacktestResult, MetricsResult
    Never receives: Model
    """

    def render(self, result, metrics) -> None:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Type coercion for --set values
# ---------------------------------------------------------------------------

# Resolved type hints for Model — built once at module load.
# get_type_hints() resolves forward references and PEP 563 string annotations,
# which field.type alone cannot do under `from __future__ import annotations`.
_MODEL_FIELD_TYPES: dict[str, Any] = {}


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
    return _MODEL_FIELD_TYPES


def _parse_ticker_token(token: str, default_source: str) -> "TickerConfig":
    """
    Parse a single ticker token into a TickerConfig.

    Token grammar: [SOURCE|]TICKER

    The SOURCE| prefix is not a documented CLI feature — the model INI source
    field is the authoritative source declaration. default_source is always
    model.source, resolved in _apply_overrides() after the model is loaded.

    Date bounds (valid_from / valid_to) are not supported in CLI tokens —
    those are an INI-only concern.
    """
    from tassall.contracts import TickerConfig
    if "|" in token:
        source_part, ticker = token.split("|", 1)
        source = source_part.strip() or default_source
        ticker = ticker.strip()
    else:
        source = default_source
        ticker = token.strip()
    if not ticker:
        raise ValueError(f"Ticker token {token!r}: ticker symbol is empty")
    return TickerConfig(ticker=ticker, source=source)


def _coerce_value(param: str, raw: str) -> Any:
    """
    Coerce a raw string value to the correct Python type for Model field `param`.

    Supported field types and their --set syntax:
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
    hints = _model_field_types()
    if param not in hints:
        valid = sorted(f.name for f in dataclasses.fields(Model))
        raise ValueError(
            f"Unknown Model field: {param!r}. "
            f"Valid fields: {valid}"
        )

    hint = hints[param]

    # Normalise Optional[X] / X | None → X
    import types as _types
    origin = getattr(hint, "__origin__", None)
    args   = getattr(hint, "__args__", ())

    if origin is _types.UnionType or str(origin) in ("<class 'typing.Union'>", "typing.Union"):
        non_none = [a for a in args if a is not type(None)]
        hint   = non_none[0] if non_none else str
        origin = getattr(hint, "__origin__", None)
        args   = getattr(hint, "__args__", ())

    # list[TickerConfig] — return raw strings; resolved to TickerConfig
    # in _apply_overrides() using model.source (not available at parse time)
    from tassall.contracts import TickerConfig
    if origin is list and args and args[0] is TickerConfig:
        tokens = [t.strip() for t in raw.replace(",", " ").split() if t.strip()]
        return tokens   # list[str] intentionally — not list[TickerConfig] yet

    # Single TickerConfig (risk_free_ticker, benchmark_ticker)
    # Return raw string; resolved in _apply_overrides()
    if hint is TickerConfig:
        return raw.strip()

    # list[int] and other list types
    if origin is list:
        item_type = args[0] if args else str
        return [item_type(v.strip()) for v in raw.split(",")]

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

    # str and anything else — pass through as-is
    return raw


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
    eq    = arg.index("=")
    param = arg[:eq].strip().replace("-", "_")
    raw   = arg[eq + 1:]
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
        lo   = int(m.group(1))
        hi   = int(m.group(2))
        step = int(m.group(3)) if m.group(3) else 1
        return list(range(lo, hi + 1, step))

    raise ValueError(
        f"Unrecognised sweep glob token: {s!r}. "
        "Expected formats: [lo-hi], [lo-hi:step], or {a,b,c,...}"
    )


_TICKER_LIST_FIELD_NAMES = frozenset({
    "offensive_tickers", "defensive_tickers", "possession_tickers"
})


def _is_ticker_list_field(param: str) -> bool:
    return param in _TICKER_LIST_FIELD_NAMES


def _parse_sweep_arg(arg: str) -> tuple[str, list[Any]]:
    """
    Parse a --sweep argument into a (param_name, values) tuple.

    For numeric fields: param_name=<glob> [<glob> ...]
      Each <glob> is a curl-style range or explicit list. Multiple globs produce
      groups whose Cartesian product generates list values.
        lbp_lengths=[1-3]         → [[1,2,3]]           (one group)
        lbp_lengths=[1-3] [1-3]  → [[1,2,3],[1,2,3]]   (9 combinations)

    For ticker list fields (offensive_tickers, defensive_tickers, possession_tickers):
      param_name=TOKEN TOKEN ...
      Space-separated bare ticker tokens. Each token becomes one sweep variant.
      The entire argument must be quoted to prevent shell expansion.
        offensive_tickers=VFINX VGTSX VBMFX → ["VFINX", "VGTSX", "VBMFX"]

    Args:
        arg: Full --sweep argument string.

    Returns:
        (param_name, values) where values is list[str] for ticker fields or
        list[list[int]] for numeric fields.

    Raises:
        ValueError: if the argument cannot be parsed.

    Examples:
        >>> _parse_sweep_arg("lbp_lengths=[1-3]")
        ('lbp_lengths', [[1, 2, 3]])
        >>> _parse_sweep_arg("offensive_tickers=SPY EFA IEF")
        ('offensive_tickers', ['SPY', 'EFA', 'IEF'])
    """
    eq = arg.index("=")
    param = arg[:eq].strip().replace("-", "_")
    raw = arg[eq + 1:].strip()

    if _is_ticker_list_field(param):
        tokens = [t.strip() for t in raw.split() if t.strip()]
        return param, tokens   # list[str] — one value per variant

    globs_str = raw
    glob_tokens = re.findall(r"\[[^\]]+\]|\{[^}]+\}", globs_str)
    if not glob_tokens:
        raise ValueError(
            f"No glob tokens found in --sweep argument: {arg!r}. "
            "Expected at least one [lo-hi] or {a,b,...} token after '='."
        )

    groups = [_parse_glob(t) for t in glob_tokens]
    return param, groups


def _expand_sweeps(
    model_name: str,
    sweep_args: list[str],
    base_overrides: dict[str, Any] | None = None,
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

    parsed: list[tuple[str, list[Any]]] = []
    for arg in sweep_args:
        param, groups = _parse_sweep_arg(arg)
        parsed.append((param, groups))

    per_param_combos: list[tuple[str, list[Any]]] = []
    for param, groups in parsed:
        if groups and isinstance(groups[0], str):
            # Ticker sweep — each string is one combo value directly
            per_param_combos.append((param, groups))
        else:
            # Numeric sweep — cross-product of glob groups
            combos = [list(combo) for combo in itertools.product(*groups)]
            per_param_combos.append((param, combos))

    param_names       = [p for p, _ in per_param_combos]
    param_combo_lists = [combos for _, combos in per_param_combos]

    specs: list[RunSpec] = []
    for cross_combo in itertools.product(*param_combo_lists):
        # Start from base_overrides; sweep overrides win on conflict.
        overrides: dict[str, Any] = dict(base)
        variant_parts: list[str] = []
        for param, value_list in zip(param_names, cross_combo):
            if isinstance(value_list, str):
                # Ticker sweep value — wrap in list[str] for _apply_overrides()
                overrides[param] = [value_list]
                label = f"{param}={value_list}"
            else:
                # Numeric sweep — existing behaviour (list[int])
                overrides[param] = value_list
                label = (f"{param}={value_list[0]}" if len(value_list) == 1
                         else f"{param}={value_list}")
            variant_parts.append(label)

        specs.append(RunSpec(
            model_name=model_name,
            overrides=overrides,
            variant=";".join(variant_parts),
        ))

    return specs


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    # Configure logging once, here, before anything else runs.
    # TASSALL_DEBUG=1 enables DEBUG level for verbose output (cache paths,
    # row counts, splice ratios, etc.). Default is INFO.
    level = logging.DEBUG if os.environ.get("TASSALL_DEBUG") else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )

    parser = argparse.ArgumentParser(
        description="TASSALL backtesting engine",
        epilog=(
            "Examples:\n"
            "  tassall TDM\n"
            "  tassall TDM ADM\n"
            "  tassall TDM --set start_date=1872-01-01\n"
            "  tassall TDM --set start_date=1872-01-01 --set start_balance=50000\n"
            "  tassall TDM --sweep lbp_lengths=[1-12]\n"
            "  tassall TDM --sweep lbp_lengths=[1-12] --set start_date=1872-01-01\n"
            "  tassall TDM ADM --sweep lbp_lengths=[1-12]           (24 runs)\n"
            "  tassall TDM --sweep lbp_lengths=[1-3] [1-3]          (9 runs)\n"
            "  tassall TDM --sweep lbp_lengths=[1-3] --sweep lbp_weights=[1-3]  (9 runs)\n"
            "\n"
            "--sweep glob formats:\n"
            "  [lo-hi]       inclusive integer range, step 1\n"
            "  [lo-hi:step]  inclusive integer range with step\n"
            "  {a,b,c}       explicit integer value list\n"
            "\n"
            "--set value formats:\n"
            "  date          YYYY-MM-DD  (e.g. start_date=1872-01-01)\n"
            "  float         50000       (e.g. start_balance=50000)\n"
            "  int           2           (e.g. num_assets=2)\n"
            "  str           ME          (e.g. trading_frequency=ME)\n"
            "  list[int]     3,6,12      (e.g. lbp_lengths=3,6,12)\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("models", nargs="+", help="Model name(s) to run")
    parser.add_argument("--config-dir", type=Path, default=None,
                        help="Directory to search for model INI files")
    parser.add_argument("--force-refresh", action="store_true",
                        help="Bypass market data cache")
    parser.add_argument("--debug", action="store_true",
                        help="Enable DEBUG level logging")
    parser.add_argument("--dump-excel", action="store_true",
                        help="Write raw layer DataFrames to Excel for debugging "
                             "(outputs/{model}_debug_{timestamp}.xlsx)")
    parser.add_argument("--generate-excel", action="store_true",
                        help="Write formatted presentation Excel output "
                             "(outputs/{model}_Results_{timestamp}.xlsx)")
    parser.add_argument(
        "--sweep", action="append", default=[], metavar="PARAM=GLOB [GLOB ...]",
        help=(
            "Sweep a model parameter over a range of values. "
            "Format: param_name=<glob> [<glob> ...] where glob is [lo-hi], "
            "[lo-hi:step], or {a,b,c}. Repeatable for multi-param sweeps. "
            "Applies to ALL model names given. "
            "Example: --sweep lbp_lengths=[1-12]"
        ),
    )
    parser.add_argument(
        "--set", action="append", default=[], metavar="PARAM=VALUE",
        dest="set_args",
        help=(
            "Override a single model parameter for all runs in this batch. "
            "Format: param_name=value. Repeatable. "
            "Value is coerced to the field's declared type. "
            "Examples: --set start_date=1872-01-01  --set start_balance=50000  "
            "--set lbp_lengths=3,6,12"
        ),
    )
    args = parser.parse_args()

    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)

    # Parse --set args into base_overrides (applied to every run in the batch).
    base_overrides: dict[str, Any] = {}
    for set_arg in args.set_args:
        try:
            param, value = _parse_set_arg(set_arg)
            base_overrides[param] = value
        except ValueError as e:
            parser.error(str(e))

    # Build RunSpec list: expand sweeps per model, then concatenate.
    all_specs: list[RunSpec] = []
    for model_name in args.models:
        try:
            specs = _expand_sweeps(model_name, args.sweep, base_overrides)
        except ValueError as e:
            parser.error(str(e))
        all_specs.extend(specs)

    orchestrator = Orchestrator(force_refresh=args.force_refresh)
    records = orchestrator.run_batch(
        runs=all_specs,
        config_dir=args.config_dir,
        dump_excel=args.dump_excel,
        generate_excel=args.generate_excel,
    )

    _print_summary_block(records)


if __name__ == "__main__":
    main()