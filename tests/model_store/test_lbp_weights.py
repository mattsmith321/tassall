"""Unit tests for named LBP weight-symbol resolution."""

import pytest

from tassall.model_store.lbp_weights import (
    EV_STEPS,
    WEIGHT_SYMBOLS,
    enumerate_ev_weights,
    is_weight_symbol,
    resolve_weight_symbol,
)

EXPECTED_COUNT_WEIGHTS = {
    "EQ": {
        1: [100],
        2: [50, 50],
        3: [33, 33, 34],
        4: [25, 25, 25, 25],
        5: [20, 20, 20, 20, 20],
    },
    "EX": {
        1: [100],
        2: [67, 33],
        3: [57, 29, 14],
        4: [53, 27, 13, 7],
        5: [52, 26, 13, 6, 3],
    },
    "LL": {
        1: [100],
        2: [67, 33],
        3: [50, 33, 17],
        4: [40, 30, 20, 10],
        5: [33, 27, 20, 13, 7],
    },
    "LS": {
        1: [100],
        2: [51, 49],
        3: [35, 33, 32],
        4: [28, 26, 24, 22],
        5: [24, 22, 20, 18, 16],
    },
}


@pytest.mark.parametrize(
    ("symbol", "n", "expected"),
    [
        (symbol, n, expected)
        for symbol, by_count in EXPECTED_COUNT_WEIGHTS.items()
        for n, expected in by_count.items()
    ],
)
def test_count_based_symbol_expected_vectors(symbol, n, expected):
    result = resolve_weight_symbol(symbol, list(range(1, n + 1)), ["M"] * n)
    assert result == expected
    assert len(result) == n
    assert sum(result) == 100


def test_equal_n8_uses_round_half_up():
    result = resolve_weight_symbol("EQ", list(range(1, 9)), ["M"] * 8)
    assert result == [13, 13, 13, 13, 13, 13, 13, 9]


@pytest.mark.parametrize(
    ("lengths", "expected"),
    [
        ([1, 3, 6, 12], [63, 21, 11, 5]),
        ([1, 3, 6], [67, 22, 11]),
    ],
)
def test_kw_monthly_expected_vectors(lengths, expected):
    result = resolve_weight_symbol("KW", lengths, ["M"] * len(lengths))
    assert result == expected
    assert len(result) == len(lengths)
    assert sum(result) == 100


def test_kw_mixed_units_convert_daily_lengths_to_months():
    result = resolve_weight_symbol(
        "KW",
        [21, 3, 126, 12],
        ["D", "M", "D", "M"],
    )
    assert result == [63, 21, 11, 5]


@pytest.mark.parametrize("symbol", sorted(WEIGHT_SYMBOLS))
@pytest.mark.parametrize("n", range(2, 6))
def test_reversed_symbol_mirrors_final_distribution(symbol, n):
    lengths = list(range(1, n + 1))
    units = ["M"] * n

    forward = resolve_weight_symbol(symbol, lengths, units)
    result = resolve_weight_symbol(f"-{symbol}", lengths, units)

    assert result == list(reversed(forward))
    assert len(result) == n
    assert sum(result) == 100


def test_reversed_kw_expected_vector():
    assert resolve_weight_symbol("-KW", [1, 3, 6], ["M"] * 3) == [11, 22, 67]


def test_reversed_ex_expected_vector():
    assert resolve_weight_symbol("-EX", [1, 3, 6], ["M"] * 3) == [14, 29, 57]


def test_reversed_single_slot_is_no_op():
    assert resolve_weight_symbol("-EQ", [1], ["M"]) == [100]


def test_kw_unsupported_unit_raises():
    with pytest.raises(ValueError, match="unsupported KW unit"):
        resolve_weight_symbol("KW", [1], ["W"])


@pytest.mark.parametrize("length", [0, -1])
def test_kw_non_positive_length_raises(length):
    with pytest.raises(ValueError, match="must be positive"):
        resolve_weight_symbol("KW", [length], ["M"])


@pytest.mark.parametrize(
    ("symbol", "n"),
    [
        ("EX", 8),
        ("LS", 12),
    ],
)
def test_distribution_below_one_raises(symbol, n):
    with pytest.raises(ValueError, match="at least 1"):
        resolve_weight_symbol(symbol, list(range(1, n + 1)), ["M"] * n)


def test_reversed_distribution_below_one_raises():
    with pytest.raises(ValueError, match="at least 1"):
        resolve_weight_symbol("-EX", list(range(1, 9)), ["M"] * 8)


def test_empty_lengths_raise():
    with pytest.raises(ValueError, match="must not be empty"):
        resolve_weight_symbol("EQ", [], [])


def test_lengths_units_count_mismatch_raises():
    with pytest.raises(ValueError, match="same number of entries"):
        resolve_weight_symbol("EQ", [1, 3], ["M"])


@pytest.mark.parametrize("value", ["eq", "Eq", " kw ", "-EQ", "-eq", " -KW "])
def test_is_weight_symbol_case_insensitive(value):
    assert is_weight_symbol(value)


@pytest.mark.parametrize(
    "value",
    [
        "100",
        "ZZ",
        "",
        "--EQ",
        "-",
        "-ZZ",
        "- EX",
        "-\tKW",
        "EV(25)",
        "-EV(25)",
        "-5",
        "-100",
    ],
)
def test_is_weight_symbol_rejects_non_symbols(value):
    assert not is_weight_symbol(value)


def test_weight_symbol_registry_is_exact():
    assert WEIGHT_SYMBOLS == frozenset({"EQ", "EX", "LL", "LS", "KW"})


def test_ev_step_registry_is_exact():
    assert EV_STEPS == frozenset({5, 10, 20, 25})


def test_ev_25_two_slots_exact_order():
    assert enumerate_ev_weights(25, 2) == [
        [0, 100],
        [25, 75],
        [50, 50],
        [75, 25],
        [100, 0],
    ]


@pytest.mark.parametrize(
    ("step", "expected_counts"),
    [
        (5, [21, 231, 1771, 10626]),
        (10, [11, 66, 286, 1001]),
        (20, [6, 21, 56, 126]),
        (25, [5, 15, 35, 70]),
    ],
)
def test_ev_counts_and_vector_invariants(step, expected_counts):
    for arity, expected_count in zip(range(2, 6), expected_counts, strict=True):
        vectors = enumerate_ev_weights(step, arity)
        assert len(vectors) == expected_count
        assert all(len(vector) == arity for vector in vectors)
        assert all(sum(vector) == 100 for vector in vectors)
        assert [0] * (arity - 1) + [100] in vectors
        assert [100] + [0] * (arity - 1) in vectors


@pytest.mark.parametrize("step", [3, 15, 50])
def test_ev_invalid_step_raises(step):
    with pytest.raises(ValueError, match="EV step must be one of 5, 10, 20, 25"):
        enumerate_ev_weights(step, 2)


@pytest.mark.parametrize("arity", [0, -1])
def test_ev_invalid_arity_raises(arity):
    with pytest.raises(ValueError, match="EV arity must be at least 1"):
        enumerate_ev_weights(25, arity)
