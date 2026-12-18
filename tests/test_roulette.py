import hashlib
from collections import Counter

import pytest

from exts.utils.economy import EconomyError
from exts.utils.roulette import (
    ACCEPT_BELOW,
    BLACK,
    OUTSIDE,
    POCKETS,
    RED,
    TABLE_BETS,
    WHEEL,
    Bet,
    check_limits,
    colour,
    inside_bet,
    merge,
    outside_bet,
    parse_numbers,
    pick_bet,
    seed_hash,
    spin,
)
from exts.utils.tuning import CHIPS, DEFAULT_CHIP, MAX_BET, MAX_ROUND, MIN_BET, PAYOUTS


def every_bet(amount: int = 100) -> list[Bet]:
    bets = [Bet(kind, spot, amount) for kind, spots in TABLE_BETS.items() for spot in sorted(spots)]
    return bets + [outside_bet(key, amount) for key in OUTSIDE]


def test_wheel_has_every_pocket_once() -> None:
    assert sorted(WHEEL) == list(range(37)) and POCKETS == 37
    assert len(RED) == len(BLACK) == 18 and not RED & BLACK
    assert colour(0) == "zero" and colour(1) == "red" and colour(2) == "black"


def test_table_has_the_usual_spots() -> None:
    counts = {kind: len(spots) for kind, spots in TABLE_BETS.items()}
    assert counts == {"straight": 37, "split": 60, "street": 14, "corner": 23, "six_line": 11}


@pytest.mark.parametrize("bet", every_bet(), ids=lambda bet: f"{bet.kind}-{'.'.join(map(str, bet.numbers))}")
def test_every_bet_against_every_outcome(bet: Bet) -> None:
    for result in range(37):
        expected = bet.amount * (PAYOUTS[bet.kind] + 1) if result in bet.numbers else 0
        assert bet.payout(result) == expected
    # every spot returns 36 for each 37 staked across the wheel, so the house edge is the zero alone
    assert sum(bet.payout(result) for result in range(37)) == 36 * bet.amount


def test_zero_loses_every_outside_bet() -> None:
    assert all(outside_bet(key, 100).payout(0) == 0 for key in OUTSIDE)


@pytest.mark.parametrize(
    ("text", "kind", "numbers"),
    [
        ("17", "straight", (17,)),
        ("0", "straight", (0,)),
        ("17 18", "split", (17, 18)),
        ("17, 20", "split", (17, 20)),
        ("0 2", "split", (0, 2)),
        ("1 2 3", "street", (1, 2, 3)),
        ("0 1 2", "street", (0, 1, 2)),
        ("17 18 20 21", "corner", (17, 18, 20, 21)),
        ("0 1 2 3", "corner", (0, 1, 2, 3)),
        ("7-12", "six_line", (7, 8, 9, 10, 11, 12)),
        ("7 to 12", "six_line", (7, 8, 9, 10, 11, 12)),
    ],
)
def test_pick_bet_infers_the_kind(text: str, kind: str, numbers: tuple[int, ...]) -> None:
    bet = pick_bet(text, 250)
    assert (bet.kind, bet.numbers, bet.amount) == (kind, numbers, 250)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("1 2 3 4 5", "bet_shape"),
        ("17 19", "split_touch"),
        ("3 4", "split_touch"),
        ("1 2 4 6", "corner_square"),
        ("1-4", "corner_square"),
        ("2 3 4", "street_row"),
        ("x", "bet_numbers"),
        ("", "bet_numbers"),
        ("37", "bet_range"),
        ("5 5", "bet_repeat"),
    ],
)
def test_pick_bet_refuses_bad_shapes(text: str, code: str) -> None:
    with pytest.raises(EconomyError) as caught:
        pick_bet(text, 250)
    assert caught.value.code == code


def test_inside_bet_shortcuts() -> None:
    assert inside_bet("street", [8], 10).numbers == (7, 8, 9)
    assert inside_bet("six_line", [8, 11], 10).numbers == (7, 8, 9, 10, 11, 12)
    with pytest.raises(EconomyError):
        inside_bet("six_line", [8, 14], 10)


def test_parse_numbers_splits_on_common_separators() -> None:
    assert parse_numbers("1, 2/3 & 4+5") == [1, 2, 3, 4, 5]


def test_merge_adds_up_the_same_spot() -> None:
    merged = merge([outside_bet("red", 100), pick_bet("17", 50), outside_bet("red", 25)])
    assert [(bet.kind, bet.amount) for bet in merged] == [("red", 125), ("straight", 50)]


def test_limits() -> None:
    check_limits([], [outside_bet("red", MIN_BET)])
    with pytest.raises(EconomyError, match="bet_min"):
        check_limits([], [outside_bet("red", MIN_BET - 1)])
    with pytest.raises(EconomyError, match="bet_max"):
        check_limits([outside_bet("red", MAX_BET)], [outside_bet("red", MIN_BET)])
    spread = [outside_bet(key, MAX_BET) for key in OUTSIDE][: MAX_ROUND // MAX_BET]
    with pytest.raises(EconomyError, match="round_max"):
        check_limits(spread, [pick_bet("17", MIN_BET)])


def test_chips_fit_the_limits() -> None:
    assert DEFAULT_CHIP in CHIPS and list(CHIPS) == sorted(CHIPS)
    assert all(MIN_BET <= chip <= MAX_BET for chip in CHIPS)


def test_spin_is_fixed_by_the_seed_and_the_round() -> None:
    seed = bytes(range(32))
    assert spin(seed, 7) == spin(seed, 7)
    assert 0 <= spin(seed, 7) < 37
    assert seed_hash(seed) == hashlib.sha256(seed).hexdigest()
    assert ACCEPT_BELOW == 222 and ACCEPT_BELOW % POCKETS == 0


def test_spin_is_uniform() -> None:
    rounds = 37 * 400
    counts = Counter(spin(hashlib.sha256(str(index).encode()).digest(), index) for index in range(rounds))
    expected = rounds / 37
    chi_square = sum((counts[pocket] - expected) ** 2 / expected for pocket in range(37))
    # 36 degrees of freedom, p = 0.001
    assert chi_square < 67.98
