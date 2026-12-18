import asyncio
import datetime
import random

import pytest
from conftest import requires_db

from exts.utils.economy import EconomyError, EconomyStore, add_spork, yoink_fine
from exts.utils.roulette import RouletteStore, outside_bet, pick_bet
from exts.utils.tuning import (
    BEG_RANGE,
    BEG_SPORK,
    DRAWER_SIZE,
    HACK_MIN,
    MINE_RANGE,
    SECRET_INPUTS,
    SECRET_RECIPE,
    STARTER_TIER,
    STARTING_BALANCE,
    TIERS,
    YOINK_TAKE,
)

pytestmark = requires_db
PRICES = {tier.key: tier.price for tier in TIERS}


class Rigged(random.Random):
    # every coin flip lands on the same roll
    def __init__(self, roll: float) -> None:
        super().__init__(0)
        self.roll = roll

    def random(self) -> float:
        return self.roll


def now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


@pytest.fixture
async def store(pool) -> EconomyStore:
    await pool.execute("TRUNCATE economy_wallets, economy_sporks, economy_ticks, roulette_rounds, roulette_bets")
    return EconomyStore(pool)


async def set_balance(store: EconomyStore, user_id: int, balance: int) -> None:
    await store.wallet(user_id, now())
    await store.pool.execute("UPDATE economy_wallets SET balance = $2 WHERE user_id = $1", user_id, balance)


async def give(store: EconomyStore, user_id: int, *kinds: str) -> None:
    async with store.pool.acquire() as conn:
        for kind in kinds:
            await add_spork(conn, user_id, kind, now())


async def test_one_wallet_per_person_with_a_starter_spork(store: EconomyStore) -> None:
    wallet = await store.wallet(1, now())
    assert wallet is not None and wallet.balance == STARTING_BALANCE
    assert wallet.equipped is not None and wallet.equipped.kind == STARTER_TIER
    again = await store.wallet(1, now())
    assert again == wallet
    assert await store.wallet(2, now(), create=False) is None


async def test_concurrent_mines_all_count(store: EconomyStore) -> None:
    results = await asyncio.gather(*(store.mine(1, now(), random.Random(index)) for index in range(25)))
    wallet = await store.wallet(1, now())
    assert wallet is not None
    assert wallet.balance == STARTING_BALANCE + sum(result.amount for result in results)
    assert sum(result.snapped for result in results) == 1
    with_spork = [result for result in results if result.spork is not None]
    assert len(with_spork) == 20 and all(result.amount >= MINE_RANGE[0] for result in with_spork)


async def test_concurrent_bets_never_overdraw(store: EconomyStore) -> None:
    roulette = RouletteStore(store.pool)
    await set_balance(store, 1, 10_000)
    round_id = await roulette.open_round(9, 9, 1, b"seed", now())

    async def bet() -> bool:
        try:
            await roulette.place(round_id, 1, [outside_bet("red", 2_500)], now())
        except EconomyError:
            return False
        return True

    placed = await asyncio.gather(*(bet() for _ in range(20)))
    wallet = await store.wallet(1, now())
    assert sum(placed) == 4 and wallet is not None and wallet.balance == 0
    assert sum(placed_bet.bet.amount for placed_bet in await roulette.bets(round_id)) == 10_000


async def test_settle_pays_winners_and_refunds_return_stakes(store: EconomyStore) -> None:
    roulette = RouletteStore(store.pool)
    await set_balance(store, 1, 10_000)
    await set_balance(store, 2, 10_000)
    settled = await roulette.open_round(9, 9, 1, b"seed", now())
    await roulette.place(settled, 1, [outside_bet("red", 2_500), pick_bet("17", 250)], now())
    result = await roulette.settle(settled, 17, now())
    assert result is not None and result.net(1) == 250 * 35 - 2_500
    assert await roulette.settle(settled, 17, now()) is None

    refunded = await roulette.open_round(9, 9, 2, b"seed", now())
    await roulette.place(refunded, 2, [outside_bet("black", 5_000)], now())
    assert [found.id for found in await roulette.refund_open()] == [refunded]
    first, second = await store.wallet(1, now()), await store.wallet(2, now())
    assert first is not None and first.balance == 10_000 - 2_750 + 250 * 36
    assert second is not None and second.balance == 10_000
    assert await roulette.last_bets(9, 1, settled + 10) == [outside_bet("red", 2_500), pick_bet("17", 250)]


async def test_paying_both_ways_at_once_never_deadlocks(store: EconomyStore) -> None:
    await set_balance(store, 1, 100_000)
    await set_balance(store, 2, 100_000)
    pays = [store.pay(1, 2, 1_000, now()) for _ in range(10)] + [store.pay(2, 1, 1_000, now()) for _ in range(10)]
    results = await asyncio.wait_for(asyncio.gather(*pays), timeout=10)
    first, second = await store.wallet(1, now()), await store.wallet(2, now())
    assert first is not None and second is not None
    assert first.balance + second.balance == 200_000 - sum(result.tax for result in results)


async def test_a_yoink_that_works_moves_doge_and_shields_them(store: EconomyStore) -> None:
    await set_balance(store, 1, 5_000)
    await set_balance(store, 2, 50_000)
    result = await store.yoink(1, 2, PRICES, now(), Rigged(0.0))
    taken = round(50_000 * YOINK_TAKE[0])
    assert result.success and result.amount == taken and result.balance == 5_000 + taken
    target = await store.wallet(2, now())
    assert target is not None and target.balance == 50_000 - taken
    with pytest.raises(EconomyError, match="yoink_wait"):
        await store.yoink(1, 2, PRICES, now(), Rigged(0.0))
    await set_balance(store, 3, 5_000)
    with pytest.raises(EconomyError, match="yoink_shield"):
        await store.yoink(3, 2, PRICES, now(), Rigged(0.0))


async def test_a_caught_yoink_pays_them_and_locks_you_up(store: EconomyStore) -> None:
    await set_balance(store, 1, 40_000)
    await set_balance(store, 2, 50_000)
    result = await store.yoink(1, 2, PRICES, now(), Rigged(0.999))
    fine = yoink_fine(40_000)
    assert not result.success and result.amount == fine and result.balance == 40_000 - fine
    target = await store.wallet(2, now())
    assert target is not None and target.balance == 50_000 + fine
    with pytest.raises(EconomyError, match="drawer"):
        await store.mine(1, now(), random.Random())


async def test_yoink_refusals(store: EconomyStore) -> None:
    with pytest.raises(EconomyError, match="no_wallet"):
        await store.yoink(1, 2, PRICES, now(), Rigged(0.0))
    await set_balance(store, 1, 500)
    await set_balance(store, 2, 50_000)
    with pytest.raises(EconomyError, match="yoink_poor"):
        await store.yoink(1, 2, PRICES, now(), Rigged(0.0))
    await set_balance(store, 1, 5_000)
    await set_balance(store, 2, 10)
    with pytest.raises(EconomyError, match="yoink_broke"):
        await store.yoink(1, 2, PRICES, now(), Rigged(0.0))


async def test_umbleh_spork_blocks_yoinks_and_never_misses(store: EconomyStore) -> None:
    await set_balance(store, 1, 50_000)
    await set_balance(store, 2, 50_000)
    await give(store, 2, SECRET_RECIPE.result)
    async with store.pool.acquire() as conn:
        held = await conn.fetchval("SELECT id FROM economy_sporks WHERE user_id = 2 AND tier = $1", SECRET_RECIPE.result)
    await store.equip(2, held, now())
    with pytest.raises(EconomyError, match="yoink_umbleh"):
        await store.yoink(1, 2, PRICES, now(), Rigged(0.0))
    result = await store.yoink(2, 1, PRICES, now(), Rigged(0.999))
    assert result.success
    hacked = await store.hack(2, now(), Rigged(0.999))
    assert hacked.success


async def test_search_pays_finds_busts_and_waits(store: EconomyStore) -> None:
    result = await store.search(1, now(), Rigged(0.999))
    assert not result.busted and result.found is None and result.balance == STARTING_BALANCE + result.amount
    with pytest.raises(EconomyError, match="search_wait"):
        await store.search(1, now(), Rigged(0.999))
    await set_balance(store, 2, 100)
    busted = await store.search(2, now(), Rigged(0.0))
    assert busted.busted and busted.amount == 100 and busted.balance == 0
    await set_balance(store, 3, 0)
    found = await store.search(3, now(), Rigged(0.0))
    assert not found.busted and found.found is not None
    wallet = await store.wallet(3, now())
    assert wallet is not None and len(wallet.sporks) == 2


async def test_hack_pays_or_fines_and_needs_a_stake(store: EconomyStore) -> None:
    await set_balance(store, 1, HACK_MIN - 1)
    with pytest.raises(EconomyError, match="hack_poor"):
        await store.hack(1, now(), Rigged(0.0))
    await set_balance(store, 1, HACK_MIN)
    traced = await store.hack(1, now(), Rigged(0.999))
    assert not traced.success and traced.balance == HACK_MIN - traced.amount and traced.balance >= 0
    with pytest.raises(EconomyError, match="hack_wait"):
        await store.hack(1, now(), Rigged(0.0))
    await set_balance(store, 2, HACK_MIN)
    hacked = await store.hack(2, now(), Rigged(0.0))
    assert hacked.success and hacked.balance == HACK_MIN + hacked.amount


async def test_beg_gives_doge_nothing_or_a_spork(store: EconomyStore) -> None:
    begged = await store.beg(1, now(), Rigged(0.999))
    assert begged.amount >= BEG_RANGE[0] and begged.found is None
    with pytest.raises(EconomyError, match="beg_wait"):
        await store.beg(1, now(), Rigged(0.999))
    given = await store.beg(2, now(), Rigged(0.0))
    assert given.amount == 0 and given.found is not None and given.found.kind == STARTER_TIER
    nothing = await store.beg(3, now(), Rigged(BEG_SPORK))
    assert nothing.amount == 0 and nothing.found is None
    await set_balance(store, 4, 0)
    await give(store, 4, *[STARTER_TIER] * (DRAWER_SIZE - 1))
    full = await store.beg(4, now(), Rigged(0.0))
    assert full.found is None


async def test_selling_spares_keeps_the_hand_the_forged_and_the_cursed(store: EconomyStore) -> None:
    await give(store, 1, "plastic", "bamboo", "superior", "foon")
    result = await store.sell_spares(1, PRICES, now())
    assert result.count == 2
    wallet = await store.wallet(1, now())
    assert wallet is not None
    assert sorted(spork.kind for spork in wallet.sporks) == ["foon", "plastic", "superior"]
    assert wallet.equipped is not None and wallet.equipped.kind == "plastic"
    with pytest.raises(EconomyError, match="sell_none"):
        await store.sell_spares(1, PRICES, now())


async def test_buy_and_sell_one(store: EconomyStore) -> None:
    bought = await store.buy(1, "bamboo", 1, PRICES, now())
    assert bought.balance == STARTING_BALANCE - PRICES["bamboo"]
    with pytest.raises(EconomyError, match="not_buyable"):
        await store.buy(1, "superior", 1, PRICES, now())
    with pytest.raises(EconomyError, match="not_sellable"):
        await store.sell(1, SECRET_RECIPE.result, 1, PRICES, now())
    sold = await store.sell(1, "bamboo", 1, PRICES, now())
    assert 0 < sold.amount < PRICES["bamboo"]


async def test_the_secret_forge(store: EconomyStore) -> None:
    with pytest.raises(EconomyError, match="forge_top"):
        await store.forge(1, SECRET_RECIPE.tier, now(), random.Random())
    await give(store, 1, *SECRET_INPUTS)
    with pytest.raises(EconomyError, match="broke"):
        await store.forge(1, SECRET_RECIPE.tier, now(), random.Random())
    await set_balance(store, 1, SECRET_RECIPE.fee + 7)
    result = await store.forge(1, SECRET_RECIPE.tier, now(), random.Random())
    assert result.made.kind == SECRET_RECIPE.result and result.balance == 7
    wallet = await store.wallet(1, now())
    assert wallet is not None and wallet.superpowers
    assert not {spork.kind for spork in wallet.sporks} & set(SECRET_INPUTS)


async def test_leaderboard_ranks_balances_of_the_people_asked_about(store: EconomyStore) -> None:
    await set_balance(store, 1, 10)
    await set_balance(store, 2, 999_999)
    await set_balance(store, 3, 500)
    await give(store, 1, "superior")
    board = await store.leaderboard([1, 3], 10)
    assert board == [(3, 500), (1, 10)]
