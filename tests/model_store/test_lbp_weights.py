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
    "BC": {
        1: [100],
        2: [50, 50],
        3: [25, 50, 25],
        4: [13, 38, 38, 11],
        5: [6, 25, 38, 25, 6],
        6: [3, 16, 31, 31, 16, 3],
        7: [2, 9, 23, 31, 23, 9, 3],
        8: [1, 5, 16, 27, 27, 16, 5, 3],
    },
    "UC": {
        1: [100],
        2: [50, 50],
        3: [40, 20, 40],
        4: [38, 13, 13, 36],
        5: [38, 9, 6, 9, 38],
        6: [38, 8, 4, 4, 8, 38],
        9: [42, 5, 2, 1, 1, 1, 2, 5, 41],
    },
    "FL": {
        1: [100],
        2: [60, 40],
        3: [36, 48, 16],
        4: [22, 43, 29, 6],
        5: [13, 35, 35, 15, 2],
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


def test_reversed_new_symbol_expected_vectors():
    lengths = [1, 3, 6]
    units = ["M"] * 3

    assert resolve_weight_symbol("-FL", lengths, units) == [16, 48, 36]
    assert resolve_weight_symbol("-BC", lengths, units) == [25, 50, 25]
    assert resolve_weight_symbol("-UC", lengths, units) == [40, 20, 40]


def test_uc_is_distinct_from_reversed_bc():
    lengths = [1, 3, 6, 12]
    units = ["M"] * 4

    assert resolve_weight_symbol("UC", lengths, units) == [38, 13, 13, 36]
    assert resolve_weight_symbol("-BC", lengths, units) == [11, 38, 38, 13]


def test_two_slot_bell_symbols_degenerate_to_equal():
    lengths = [1, 3]
    units = ["M"] * 2

    expected = resolve_weight_symbol("EQ", lengths, units)
    assert resolve_weight_symbol("BC", lengths, units) == expected
    assert resolve_weight_symbol("UC", lengths, units) == expected


def test_reversed_single_slot_is_no_op():
    assert resolve_weight_symbol("-EQ", [1], ["M"]) == [100]


def test_kw_weekly_expected_vector():
    assert resolve_weight_symbol("KW", [1, 3, 6], ["W"] * 3) == [67, 22, 11]


def test_kw_mixed_weekly_monthly_daily_units():
    assert resolve_weight_symbol("KW", [1, 1, 5], ["W", "M", "D"]) == [45, 11, 44]


@pytest.mark.parametrize("length", [0, -1])
def test_kw_non_positive_length_raises(length):
    with pytest.raises(ValueError, match="must be positive"):
        resolve_weight_symbol("KW", [length], ["M"])


@pytest.mark.parametrize(
    ("symbol", "n"),
    [
        ("EX", 8),
        ("LS", 12),
        ("BC", 9),
        ("UC", 10),
        ("FL", 6),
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


@pytest.mark.parametrize(
    "value",
    ["eq", "Eq", " kw ", "-EQ", "-eq", " -KW ", "BC", "uc", "fl", " -FL ", "-bc"],
)
def test_is_weight_symbol_case_insensitive(value):
    assert is_weight_symbol(value)


@pytest.mark.parametrize(
    "value",
    [
        "100",
        "ZZ",
        "",
        "--EQ",
        "--FL",
        "-",
        "-ZZ",
        "- EX",
        "- FL",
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
    assert WEIGHT_SYMBOLS == frozenset({"EQ", "EX", "LL", "LS", "KW", "BC", "UC", "FL"})


@pytest.mark.parametrize(
    ("symbol", "max_n"),
    [("BC", 8), ("UC", 9), ("FL", 5)],
)
def test_new_symbol_valid_range_invariants(symbol, max_n):
    for n in range(1, max_n + 1):
        weights = resolve_weight_symbol(symbol, list(range(1, n + 1)), ["M"] * n)
        assert len(weights) == n
        assert sum(weights) == 100
        assert all(weight >= 1 for weight in weights)


def test_ev_step_registry_is_exact():
    assert EV_STEPS == frozenset({5, 10, 20, 25})


def test_ev_25_two_slots_exact_order():
    assert enumerate_ev_weights(25, 2) == [
        [25, 75],
        [50, 50],
        [75, 25],
    ]


@pytest.mark.parametrize(
    ("step", "expected_counts"),
    [
        (5, {2: 19, 3: 171, 4: 969, 5: 3876}),
        (10, {2: 9, 3: 36, 4: 84, 5: 126}),
        (20, {2: 4, 3: 6, 4: 4, 5: 1}),
        (25, {2: 3, 3: 3, 4: 1}),
    ],
)
def test_ev_counts_and_vector_invariants(step, expected_counts):
    for arity, expected_count in expected_counts.items():
        vectors = enumerate_ev_weights(step, arity)
        assert len(vectors) == expected_count
        assert all(len(vector) == arity for vector in vectors)
        assert all(sum(vector) == 100 for vector in vectors)
        assert [0] * (arity - 1) + [100] not in vectors
        assert [100] + [0] * (arity - 1) not in vectors
        assert all(all(part >= step for part in vector) for vector in vectors)
        first_slots = [vector[0] for vector in vectors]
        assert first_slots == sorted(first_slots)


def test_ev_10_two_slots_exact_order():
    assert enumerate_ev_weights(10, 2) == [
        [10, 90],
        [20, 80],
        [30, 70],
        [40, 60],
        [50, 50],
        [60, 40],
        [70, 30],
        [80, 20],
        [90, 10],
    ]


@pytest.mark.parametrize("step", sorted(EV_STEPS))
def test_ev_feasibility_boundary(step):
    total = 100 // step
    assert enumerate_ev_weights(step, total) == [[step] * total]
    with pytest.raises(ValueError):
        enumerate_ev_weights(step, total + 1)


@pytest.mark.parametrize("step", sorted(EV_STEPS))
def test_ev_arity_one_is_full_weight(step):
    assert enumerate_ev_weights(step, 1) == [[100]]


def test_ev_infeasible_step_arity_raises():
    with pytest.raises(ValueError) as exc_info:
        enumerate_ev_weights(25, 5)

    message = str(exc_info.value)
    assert "EV(25)" in message
    assert "5 slots" in message
    assert "125" in message
    assert "> 100" in message
    assert "smaller step" in message


@pytest.mark.parametrize("step", [3, 15, 50])
def test_ev_invalid_step_raises(step):
    with pytest.raises(ValueError, match="EV step must be one of 5, 10, 20, 25"):
        enumerate_ev_weights(step, 2)


@pytest.mark.parametrize("arity", [0, -1])
def test_ev_invalid_arity_raises(arity):
    with pytest.raises(ValueError, match="EV arity must be at least 1"):
        enumerate_ev_weights(25, arity)
