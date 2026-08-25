"""Resolve named LBP weight symbols to concrete integer distributions."""

from math import comb

WEIGHT_SYMBOLS: frozenset[str] = frozenset(
    {"EQ", "EX", "LL", "LS", "KW", "BC", "UC", "FL"}
)
EV_STEPS: frozenset[int] = frozenset({5, 10, 20, 25})

# Mirrors _TRADING_DAYS_PER_MONTH in indicators/lbp.py. Duplicated (not
# imported) to keep ModelStore from reaching down into the Indicator layer.
_TRADING_DAYS_PER_MONTH: int = 21

# Success probability for the FL (front-skewed bell) binomial pmf. p < 0.5
# shifts the mode toward the front (short lookbacks).
_FL_SKEW: float = 0.4


def _parse_reverse_prefix(value: str) -> tuple[bool, str]:
    """Split an optional single leading '-'; return (reversed, base_upper)."""
    token = value.strip().upper()
    if token.startswith("-"):
        return True, token[1:]
    return False, token


def is_weight_symbol(value: str) -> bool:
    """Return whether value is a known symbol with an optional reverse prefix."""
    _reverse, base = _parse_reverse_prefix(value)
    return base in WEIGHT_SYMBOLS


def _distribute_to_100(raw: list[float]) -> list[int]:
    """Normalize raw weights using round-half-up and a final remainder slot."""
    total = sum(raw)
    scaled = [value / total * 100 for value in raw]
    weights = [int(value + 0.5) for value in scaled[:-1]]
    weights.append(100 - sum(weights))

    if any(weight < 1 for weight in weights):
        raise ValueError(f"resolved weights must all be at least 1 (got {weights})")
    return weights


def _months(length: int, unit: str) -> float:
    """Convert one positive M, D, or W lookback length to approximate months."""
    if length <= 0:
        raise ValueError(f"KW lookback length must be positive (got {length})")
    if unit == "M":
        return float(length)
    if unit == "D":
        return length / _TRADING_DAYS_PER_MONTH
    if unit == "W":
        return length * 5 / _TRADING_DAYS_PER_MONTH
    raise ValueError(f"unsupported KW unit {unit!r}; expected 'M', 'D' or 'W'")


def _raw_eq(lengths: list[int], units: list[str]) -> list[float]:
    return [1.0] * len(lengths)


def _raw_ex(lengths: list[int], units: list[str]) -> list[float]:
    n = len(lengths)
    return [float(2 ** (n - 1 - i)) for i in range(n)]


def _raw_ll(lengths: list[int], units: list[str]) -> list[float]:
    n = len(lengths)
    return [float(n - i) for i in range(n)]


def _raw_ls(lengths: list[int], units: list[str]) -> list[float]:
    n = len(lengths)
    return [100 / n + (n - 1) - 2 * i for i in range(n)]


def _raw_kw(lengths: list[int], units: list[str]) -> list[float]:
    return [
        1 / _months(length, unit) for length, unit in zip(lengths, units, strict=True)
    ]


def _raw_bc(lengths: list[int], units: list[str]) -> list[float]:
    n = len(lengths)
    return [float(comb(n - 1, i)) for i in range(n)]


def _raw_uc(lengths: list[int], units: list[str]) -> list[float]:
    n = len(lengths)
    return [1.0 / comb(n - 1, i) for i in range(n)]


def _raw_fl(lengths: list[int], units: list[str]) -> list[float]:
    n = len(lengths)
    return [
        comb(n - 1, i) * _FL_SKEW**i * (1 - _FL_SKEW) ** (n - 1 - i) for i in range(n)
    ]


# Maps each symbol to the builder for its raw (pre-normalisation) weight vector.
_RAW_BUILDERS = {
    "EQ": _raw_eq,
    "EX": _raw_ex,
    "LL": _raw_ll,
    "LS": _raw_ls,
    "KW": _raw_kw,
    "BC": _raw_bc,
    "UC": _raw_uc,
    "FL": _raw_fl,
}


def resolve_weight_symbol(
    value: str, lengths: list[int], units: list[str]
) -> list[int]:
    """
    Resolve a known weight symbol to one positive integer per length.

    The caller must first confirm the value with is_weight_symbol(). Only KW
    uses the length and unit values, but every symbol requires a non-empty,
    cardinality-matched pair. Invalid inputs and unusable distributions raise
    ValueError.
    """
    if not lengths:
        raise ValueError("lengths must not be empty")
    if len(units) != len(lengths):
        raise ValueError(
            "lengths and units must have the same number of entries "
            f"(got {len(lengths)} and {len(units)})"
        )

    reverse, base = _parse_reverse_prefix(value)
    builder = _RAW_BUILDERS.get(base)
    if builder is None:
        raise ValueError(f"unknown weight symbol {value!r}")

    weights = _distribute_to_100(builder(lengths, units))
    return list(reversed(weights)) if reverse else weights


def _compositions(total: int, arity: int) -> list[list[int]]:
    """Return ordered non-negative compositions with the first slot ascending."""
    if arity == 1:
        return [[total]]

    compositions: list[list[int]] = []
    for first in range(total + 1):
        tails = _compositions(total - first, arity - 1)
        compositions.extend([[first, *tail] for tail in tails])
    return compositions


def enumerate_ev_weights(step: int, arity: int) -> list[list[int]]:
    """
    Return every step-sized distribution of 100 over `arity` ordered slots.

    Every slot is strictly positive, and the first slot is ascending. Raises
    ValueError if `arity * step > 100`, so the step cannot fill every slot.
    """
    if step not in EV_STEPS:
        raise ValueError("EV step must be one of 5, 10, 20, 25")
    if arity < 1:
        raise ValueError("EV arity must be at least 1")

    total = 100 // step
    if arity > total:
        raise ValueError(
            f"EV({step}) cannot fill {arity} slots without a zero weight "
            f"({arity} slots * step {step} = {arity * step} > 100); "
            "use a smaller step or fewer LBP lengths"
        )

    units = _compositions(total - arity, arity)
    return [[(part + 1) * step for part in composition] for composition in units]
