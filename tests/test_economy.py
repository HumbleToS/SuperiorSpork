import random
import re
import string
from pathlib import Path

import pytest

from exts.utils.economy import (
    Spork,
    Tick,
    Wallet,
    beg_roll,
    hack_roll,
    mine_amount,
    next_tick,
    search_roll,
    search_spots,
    spares,
    spork_value,
    step_prices,
    streak_after,
    yoink_fine,
    yoink_odds,
    yoink_take,
)
from exts.utils.flavor import (
    LORE,
    LORE_LOCKED,
    LORE_SECRET,
    MARKET_EVENTS,
    POOLS,
    REFUSALS,
    SEARCH_SPOTS,
    Flavor,
    refusal,
)
from exts.utils.tuning import (
    BEG_RANGE,
    CURSED_BY_KEY,
    DAILY_RANGE,
    HACK_RANGE,
    HANDS_YIELD,
    JACKPOT_TIMES,
    MINE_RANGE,
    PRICE_BAND,
    RANKS,
    RECIPES,
    SEARCH_CHOICES,
    SEARCH_RANGE,
    SECRET_INPUTS,
    SECRET_RECIPE,
    TIER_BY_KEY,
    TIERS,
    YOINK_FINE_RANGE,
    YOINK_ODDS,
    YOINK_TAKE_CAP,
)

ROOT = Path(__file__).parent.parent


def fields_of(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def wallet(*sporks: Spork, equipped: int | None = None, balance: int = 0) -> Wallet:
    return Wallet(1, balance, equipped, 0, None, None, None, None, None, sporks)


@pytest.mark.parametrize("name", sorted(POOLS))
def test_pools_are_big_enough_and_fill_cleanly(name: str) -> None:
    pool = POOLS[name]
    assert len(pool.lines) >= 8
    assert len(set(pool.lines)) == len(pool.lines)
    for line in pool.lines:
        assert fields_of(line) <= pool.fields
        line.format_map(dict.fromkeys(pool.fields, "x"))


def test_no_em_dashes_anywhere_a_user_reads() -> None:
    texts = [line for pool in POOLS.values() for line in pool.lines]
    texts += list(REFUSALS.values()) + [headline for _, _, headline in MARKET_EVENTS]
    assert not [text for text in texts if "—" in text or "–" in text]


def test_every_refusal_the_code_raises_exists() -> None:
    raised = set()
    for path in [*ROOT.glob("exts/*.py"), *ROOT.glob("exts/utils/*.py")]:
        raised |= set(re.findall(r'EconomyError\(\s*"(\w+)"', path.read_text()))
        raised |= set(re.findall(r'refusal\(\s*"(\w+)"', path.read_text()))
    assert raised and raised <= set(REFUSALS)


def test_refusal_fills_fields() -> None:
    assert refusal("broke", balance="Ð5") == "Not enough Ð. You have Ð5."


def test_flavor_never_repeats_a_line_back_to_back() -> None:
    flavor = Flavor(random.Random(4))
    last = None
    for _ in range(300):
        line = flavor.line("mine", 1, amount="Ð1", spork="Plastic Spork")
        assert line != last
        last = line


def test_tiers_and_recipes_chain() -> None:
    keys = [tier.key for tier in TIERS]
    assert len(set(keys)) == len(keys)
    for recipe in RECIPES:
        assert keys.index(recipe.result) == keys.index(recipe.tier) + 1
        assert 0 < recipe.odds < 1 and recipe.fee > 0
    assert [tier.price for tier in TIERS] == sorted(tier.price for tier in TIERS)
    assert all(not tier.buyable for tier in TIERS if tier.durability is None)
    assert [threshold for threshold, _ in RANKS] == sorted(threshold for threshold, _ in RANKS)


def test_the_secret_recipe_is_hidden_and_reachable() -> None:
    made = TIER_BY_KEY[SECRET_RECIPE.result]
    assert made.hidden and not made.buyable and made.durability is None
    assert made.multiplier == max(tier.multiplier for tier in TIERS)
    assert all(kind in CURSED_BY_KEY or kind in TIER_BY_KEY for kind in SECRET_INPUTS)
    assert SECRET_RECIPE.tier in SECRET_INPUTS and SECRET_RECIPE.tier not in {recipe.tier for recipe in RECIPES}


def test_market_events_name_listed_tiers() -> None:
    assert all(not TIER_BY_KEY[tier].hidden and direction in (1, -1) for tier, direction, _ in MARKET_EVENTS)


def test_mine_amounts() -> None:
    rng = random.Random(1)
    plastic = Spork(1, "plastic", 20)
    low, high = MINE_RANGE
    seen_jackpot = False
    for _ in range(2000):
        amount, jackpot = mine_amount(plastic, rng)
        seen_jackpot |= jackpot
        assert low * (JACKPOT_TIMES if jackpot else 1) <= amount <= high * (JACKPOT_TIMES if jackpot else 1)
        hands, jackpot = mine_amount(None, rng)
        assert hands == HANDS_YIELD * (JACKPOT_TIMES if jackpot else 1)
    assert seen_jackpot
    assert DAILY_RANGE[0] > high


def test_streaks() -> None:
    import datetime

    today = datetime.date(2026, 12, 18)
    assert streak_after(today - datetime.timedelta(days=1), today, 4) == (5, False)
    assert streak_after(today - datetime.timedelta(days=3), today, 4) == (1, True)
    assert streak_after(None, today, 0) == (1, False)


def test_yoink_numbers() -> None:
    rng = random.Random(2)
    for balance in (1_000, 50_000, 10_000_000):
        taken = yoink_take(balance, rng)
        assert 1 <= taken <= min(balance, YOINK_TAKE_CAP)
        fine = yoink_fine(balance)
        assert min(balance, YOINK_FINE_RANGE[0]) <= fine <= YOINK_FINE_RANGE[1]
    assert yoink_odds(1, 10**12) == YOINK_ODDS[1] and yoink_odds(10**12, 1) == YOINK_ODDS[0]


def test_search_hack_and_beg_numbers() -> None:
    rng = random.Random(4)
    for _ in range(500):
        change, kind = search_roll(700, rng)
        assert -700 <= change <= SEARCH_RANGE[1] and change != 0
        assert kind is None or kind in TIER_BY_KEY or kind in CURSED_BY_KEY
        assert search_roll(0, rng)[0] >= SEARCH_RANGE[0]
        success, amount = hack_roll(2_000, False, rng)
        if success:
            assert HACK_RANGE[0] <= amount <= HACK_RANGE[1]
        else:
            assert 0 < amount <= 2_000
        assert hack_roll(2_000, True, rng)[0]
        begged, given = beg_roll(rng)
        if given or not begged:
            assert begged == 0
        else:
            assert BEG_RANGE[0] <= begged <= BEG_RANGE[1]
    assert len(set(search_spots(rng))) == SEARCH_CHOICES


def test_lore_covers_every_spork_and_fits_a_select() -> None:
    assert {tier.key for tier in TIERS} | set(CURSED_BY_KEY) | {LORE_SECRET} <= set(LORE)
    assert len(LORE) <= 25
    assert all(re.fullmatch(r"[a-z]+", key) for key in (*LORE, *SEARCH_SPOTS))
    texts = [text for entry in (*LORE.values(), LORE_LOCKED) for text in (entry.title, entry.text, entry.tag)]
    assert not [text for text in texts if "—" in text or "–" in text]


def test_spares_keep_the_hand_the_forged_and_the_cursed() -> None:
    sporks = (Spork(1, "plastic", 3), Spork(2, "plastic", 9), Spork(3, "superior", None), Spork(4, "foon", None))
    assert [spork.id for spork in spares(sporks, 1)] == [2]
    assert wallet(*sporks, equipped=1).net_worth({}) == spork_value(sporks[0], {}) + spork_value(sporks[1], {}) + 1_000_000


def test_superpowers_need_the_spork_in_hand() -> None:
    held = Spork(9, "umbleh", None)
    assert wallet(held, equipped=9).superpowers
    assert not wallet(held, Spork(1, "plastic", 3), equipped=1).superpowers


def test_prices_stay_in_their_band() -> None:
    rng = random.Random(3)
    prices = {tier.key: tier.price for tier in TIERS}
    for _ in range(500):
        prices = step_prices(prices, rng, 50.0)
    low, high = PRICE_BAND
    assert all(tier.price * low <= prices[tier.key] <= tier.price * high for tier in TIERS)


def test_ticks_count_up() -> None:
    import datetime

    now = datetime.datetime(2026, 12, 18, tzinfo=datetime.UTC)
    first = next_tick(None, random.Random(5), None, now)
    second = next_tick(first, random.Random(5), None, now)
    assert isinstance(first, Tick) and (first.number, second.number) == (1, 2)
    assert first.prices == {tier.key: tier.price for tier in TIERS}
