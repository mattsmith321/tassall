"""Resolve named LBP weight symbols to concrete integer distributions."""

WEIGHT_SYMBOLS: frozenset[str] = frozenset({"EQ", "EX", "LL", "LS", "KW"})

# Mirrors _TRADING_DAYS_PER_MONTH in indicators/lbp.py. Duplicated (not
# imported) to keep ModelStore from reaching down into the Indicator layer.
_TRADING_DAYS_PER_MONTH: int = 21


def is_weight_symbol(value: str) -> bool:
    """Return whether a trimmed, upper-cased value is a known weight symbol."""
    return value.strip().upper() in WEIGHT_SYMBOLS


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
    """Convert one positive M or D lookback length to approximate months."""
    if length <= 0:
        raise ValueError(f"KW lookback length must be positive (got {length})")
    if unit == "M":
        return float(length)
    if unit == "D":
        return length / _TRADING_DAYS_PER_MONTH
    raise ValueError(f"unsupported KW unit {unit!r}; expected 'M' or 'D'")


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

    symbol = value.strip().upper()
    n = len(lengths)
    if symbol == "EQ":
        raw = [1.0] * n
    elif symbol == "EX":
        raw = [float(2 ** (n - 1 - i)) for i in range(n)]
    elif symbol == "LL":
        raw = [float(n - i) for i in range(n)]
    elif symbol == "LS":
        raw = [100 / n + (n - 1) - 2 * i for i in range(n)]
    elif symbol == "KW":
        raw = [
            1 / _months(length, unit)
            for length, unit in zip(lengths, units, strict=True)
        ]
    else:
        raise ValueError(f"unknown weight symbol {value!r}")

    return _distribute_to_100(raw)
