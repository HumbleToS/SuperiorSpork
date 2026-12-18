from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from .flavor import MARKET_EVENTS, SEARCH_SPOTS
from .tuning import (
    BEG_COOLDOWN,
    BEG_NOTHING,
    BEG_RANGE,
    BEG_SPORK,
    CURSED,
    CURSED_BY_KEY,
    DAILY_RANGE,
    DOGE_CLAMP,
    DOGE_WEIGHT,
    DRAWER_SIZE,
    DRAWER_TIME,
    EVENT_CHANCE,
    EVENT_PERCENT,
    FORGE_INPUTS,
    HACK_COOLDOWN,
    HACK_FINE_RANGE,
    HACK_MIN,
    HACK_ODDS,
    HACK_RANGE,
    HANDS_YIELD,
    JACKPOT_ODDS,
    JACKPOT_TIMES,
    MINE_RANGE,
    PAY_RANGE,
    PAY_TAX,
    PRICE_BAND,
    RANKS,
    RECIPE_BY_TIER,
    REVERSION,
    SEARCH_BUST,
    SEARCH_BUST_RANGE,
    SEARCH_CHOICES,
    SEARCH_COOLDOWN,
    SEARCH_FINDS,
    SEARCH_RANGE,
    SECRET_INPUTS,
    SECRET_RECIPE,
    SELL_FEE,
    STARTER_TIER,
    STARTING_BALANCE,
    STREAK_BONUS,
    STREAK_BONUS_DAYS,
    TIER_BY_KEY,
    TIERS,
    TRADE_MAX,
    VOLATILITY,
    YOINK_BASE,
    YOINK_COOLDOWN,
    YOINK_FINE,
    YOINK_FINE_RANGE,
    YOINK_MIN,
    YOINK_ODDS,
    YOINK_SHIELD,
    YOINK_SLOPE,
    YOINK_TAKE,
    YOINK_TAKE_CAP,
    Cursed,
    Recipe,
    Tier,
)

if TYPE_CHECKING:
    import random
    from collections.abc import AsyncIterator, Iterable, Mapping, Sequence

    import asyncpg
    from asyncpg.pool import PoolConnectionProxy

    type Conn = asyncpg.Connection | PoolConnectionProxy

SPARK_BLOCKS = "▁▂▃▄▅▆▇█"
TIER_ORDER: dict[str, int] = {tier.key: index for index, tier in enumerate(TIERS)}
SUPERPOWERS = "umbleh"  # in hand, it can't be yoinked from, and its yoinks and hacks never miss
Prices = dict[str, int]


class EconomyError(Exception):
    # the code picks the line in flavor.REFUSALS and the fields fill it in
    def __init__(self, code: str, **fields: object) -> None:
        super().__init__(code)
        self.code = code
        self.fields = fields


def doge(amount: int) -> str:
    return f"Ð{amount:,}"


def item_name(kind: str) -> str:
    if kind in TIER_BY_KEY:
        return TIER_BY_KEY[kind].name
    return CURSED_BY_KEY[kind].name


def count_of(count: int, kind: str) -> str:
    name = item_name(kind)
    return f"{count:,} {name}" if count == 1 else f"{count:,} {name}s"


@dataclass(frozen=True)
class Spork:
    id: int
    kind: str  # a tier key or a cursed key
    durability: int | None

    @property
    def tier(self) -> Tier | None:
        return TIER_BY_KEY.get(self.kind)

    @property
    def cursed(self) -> bool:
        return self.kind in CURSED_BY_KEY

    @property
    def name(self) -> str:
        return item_name(self.kind)

    @property
    def strength(self) -> tuple[int, float]:
        # higher tier first, then the most uses left; an unbreakable spork outlasts everything
        left = math.inf if self.durability is None else self.durability
        return TIER_ORDER.get(self.kind, -1), left


@dataclass(frozen=True)
class Wallet:
    user_id: int
    balance: int
    equipped_id: int | None
    daily_streak: int
    daily_on: datetime.date | None
    mined_at: datetime.datetime | None
    drawer_until: datetime.datetime | None
    yoinked_at: datetime.datetime | None
    yoink_tried_at: datetime.datetime | None
    sporks: tuple[Spork, ...] = ()

    @classmethod
    def from_row(cls, row: asyncpg.Record, sporks: Iterable[Spork] = ()) -> Wallet:
        return cls(
            user_id=row["user_id"],
            balance=row["balance"],
            equipped_id=row["equipped_id"],
            daily_streak=row["daily_streak"],
            daily_on=row["daily_on"],
            mined_at=row["mined_at"],
            drawer_until=row["drawer_until"],
            yoinked_at=row["yoinked_at"],
            yoink_tried_at=row["yoink_tried_at"],
            sporks=tuple(sporks),
        )

    @property
    def equipped(self) -> Spork | None:
        return next((spork for spork in self.sporks if spork.id == self.equipped_id), None)

    def in_drawer(self, now: datetime.datetime) -> bool:
        return self.drawer_until is not None and self.drawer_until > now

    def net_worth(self, prices: Mapping[str, int]) -> int:
        return self.balance + sum(spork_value(spork, prices) for spork in self.sporks)

    @property
    def superpowers(self) -> bool:
        equipped = self.equipped
        return equipped is not None and equipped.kind == SUPERPOWERS


@dataclass(frozen=True)
class DailyResult:
    amount: int
    streak: int
    before: int  # the streak going in, which a reset rolls back from
    reset: bool
    balance: int


@dataclass(frozen=True)
class MineResult:
    amount: int
    spork: Spork | None  # what dug, after the dig; None for bare hands
    snapped: bool
    jackpot: bool
    balance: int


@dataclass(frozen=True)
class ForgeResult:
    recipe: Recipe
    made: Spork
    balance: int

    @property
    def success(self) -> bool:
        return not self.made.cursed

    @property
    def burned(self) -> tuple[str, ...]:
        if self.recipe == SECRET_RECIPE:
            return SECRET_INPUTS
        return (self.recipe.tier,) * FORGE_INPUTS


@dataclass(frozen=True)
class TradeResult:
    kind: str
    count: int
    amount: int
    balance: int


@dataclass(frozen=True)
class PayResult:
    amount: int
    tax: int
    balance: int


@dataclass(frozen=True)
class YoinkResult:
    success: bool
    amount: int  # taken from them, or the fine paid to them when caught
    drawer_until: datetime.datetime | None
    balance: int


@dataclass(frozen=True)
class SearchResult:
    amount: int  # what it paid, or what it cost when busted
    busted: bool
    found: Spork | None
    balance: int


@dataclass(frozen=True)
class HackResult:
    success: bool
    amount: int  # what it paid, or the fine when traced
    balance: int


@dataclass(frozen=True)
class BegResult:
    amount: int  # zero when they said no
    found: Spork | None
    balance: int


@dataclass(frozen=True)
class MarketEvent:
    tier: str
    percent: int
    headline: str

    @property
    def text(self) -> str:
        return f"{self.headline}: {TIER_BY_KEY[self.tier].short} {self.percent:+d}%"


@dataclass(frozen=True)
class Tick:
    number: int
    at: datetime.datetime
    prices: Prices
    event: MarketEvent | None = None
    doge_change: float | None = None

    @classmethod
    def from_row(cls, row: asyncpg.Record) -> Tick:
        event = None
        if row["event"] is not None and row["event_tier"] in TIER_BY_KEY:
            event = MarketEvent(row["event_tier"], row["event_percent"], row["event"])
        stored = json.loads(row["prices"])
        prices = {tier.key: int(stored.get(tier.key, tier.price)) for tier in TIERS}
        return cls(row["tick"], row["at"], prices, event, row["doge_change"])


@dataclass
class _Slot:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    holders: int = 0


class KeyedLocks:
    # a slot lives only while someone holds or waits on it, so the dict never outgrows the people mid-action
    def __init__(self) -> None:
        self._slots: dict[int, _Slot] = {}

    @contextlib.asynccontextmanager
    async def hold(self, *keys: int) -> AsyncIterator[None]:
        # sorted, so two people paying each other can never deadlock
        async with contextlib.AsyncExitStack() as stack:
            for key in sorted(set(keys)):
                await stack.enter_async_context(self._one(key))
            yield

    @contextlib.asynccontextmanager
    async def _one(self, key: int) -> AsyncIterator[None]:
        slot = self._slots.setdefault(key, _Slot())
        slot.holders += 1
        try:
            async with slot.lock:
                yield
        finally:
            slot.holders -= 1
            if slot.holders == 0:
                self._slots.pop(key, None)


wallet_locks = KeyedLocks()  # shared by the economy and the roulette table, so every wallet change takes turns


def spork_value(spork: Spork, prices: Mapping[str, int]) -> int:
    tier = spork.tier
    if tier is None:
        return 0
    price = prices.get(tier.key, tier.price)
    if tier.durability is None or spork.durability is None:
        return price
    return price * spork.durability // tier.durability


def rank_title(net_worth: int) -> str:
    title = RANKS[0][1]
    for threshold, name in RANKS:
        if net_worth >= threshold:
            title = name
    return title


def next_rank(net_worth: int) -> tuple[int, str] | None:
    return next(((threshold, name) for threshold, name in RANKS if threshold > net_worth), None)


def best_spork(sporks: Iterable[Spork]) -> Spork | None:
    usable = [spork for spork in sporks if not spork.cursed]
    return max(usable, key=lambda spork: spork.strength, default=None)


def streak_after(last_day: datetime.date | None, today: datetime.date, streak: int) -> tuple[int, bool]:
    # (the new streak, whether a streak worth mourning was lost)
    if last_day is not None and last_day == today - datetime.timedelta(days=1):
        return streak + 1, False
    return 1, last_day is not None and streak > 1


def daily_amount(streak: int, rng: random.Random) -> int:
    return rng.randint(*DAILY_RANGE) + STREAK_BONUS * min(max(streak - 1, 0), STREAK_BONUS_DAYS)


def mine_amount(spork: Spork | None, rng: random.Random) -> tuple[int, bool]:
    # (the amount, whether it hit the jackpot)
    tier = spork.tier if spork is not None else None
    amount = HANDS_YIELD if tier is None else round(rng.randint(*MINE_RANGE) * tier.multiplier)
    jackpot = rng.randrange(JACKPOT_ODDS) == 0
    return amount * JACKPOT_TIMES if jackpot else amount, jackpot


def roll_cursed(rng: random.Random) -> Cursed:
    return rng.choices(CURSED, weights=[item.weight for item in CURSED])[0]


def yoink_odds(thief_net: int, target_net: int) -> float:
    ratio = max(target_net, 1) / max(thief_net, 1)
    low, high = YOINK_ODDS
    return min(high, max(low, YOINK_BASE + YOINK_SLOPE * math.log2(ratio)))


def yoink_fine(balance: int) -> int:
    low, high = YOINK_FINE_RANGE
    return min(balance, max(low, min(high, round(balance * YOINK_FINE))))


def yoink_take(balance: int, rng: random.Random) -> int:
    return max(1, min(balance, YOINK_TAKE_CAP, round(balance * rng.uniform(*YOINK_TAKE))))


def search_spots(rng: random.Random) -> list[str]:
    return rng.sample(list(SEARCH_SPOTS), SEARCH_CHOICES)


def search_roll(balance: int, rng: random.Random) -> tuple[int, str | None]:
    # (the change to the balance, negative on a bust; what turned up besides the Ð)
    if balance > 0 and rng.random() < SEARCH_BUST:
        return -min(balance, rng.randint(*SEARCH_BUST_RANGE)), None
    amount = rng.randint(*SEARCH_RANGE)
    roll = rng.random()
    for kind, odds in SEARCH_FINDS:
        if roll < odds:
            return amount, kind
        roll -= odds
    return amount, None


def hack_roll(balance: int, superpowers: bool, rng: random.Random) -> tuple[bool, int]:
    # (whether it worked, what it paid or the fine when traced)
    if superpowers or rng.random() < HACK_ODDS:
        return True, rng.randint(*HACK_RANGE)
    return False, min(balance, rng.randint(*HACK_FINE_RANGE))


def beg_roll(rng: random.Random) -> tuple[int, bool]:
    # (the Ð, whether a spork came instead)
    roll = rng.random()
    if roll < BEG_SPORK:
        return 0, True
    if roll < BEG_SPORK + BEG_NOTHING:
        return 0, False
    return rng.randint(*BEG_RANGE), False


def spares(sporks: Iterable[Spork], equipped_id: int | None) -> list[Spork]:
    # what selling everything spare lets go of: buyable sporks out of hand, never the forged ones or the cursed
    return [spork for spork in sporks if spork.tier is not None and spork.tier.buyable and spork.id != equipped_id]


def pay_tax(amount: int) -> int:
    return math.ceil(amount * PAY_TAX)


def sell_value(sporks: Iterable[Spork], prices: Mapping[str, int]) -> int:
    return math.floor(sum(spork_value(spork, prices) for spork in sporks) * (1 - SELL_FEE))


def clamp_price(tier: Tier, price: float) -> int:
    low, high = PRICE_BAND
    return max(1, round(min(tier.price * high, max(tier.price * low, price))))


def doge_drift(change: float | None) -> float:
    if change is None or not math.isfinite(change):
        return 0.0
    return max(-DOGE_CLAMP, min(DOGE_CLAMP, change)) / 100 * DOGE_WEIGHT


def step_prices(prices: Mapping[str, int], rng: random.Random, doge_change: float | None) -> Prices:
    # a bounded random walk: a pull back toward the anchor, a random shock, and a little Dogecoin mood
    drift = doge_drift(doge_change)
    stepped: Prices = {}
    for tier in TIERS:
        offset = math.log(max(prices.get(tier.key, tier.price), 1) / tier.price)
        offset += -REVERSION * offset + drift + rng.gauss(0, VOLATILITY)
        stepped[tier.key] = clamp_price(tier, tier.price * math.exp(offset))
    return stepped


def roll_event(rng: random.Random) -> MarketEvent | None:
    if rng.random() >= EVENT_CHANCE:
        return None
    tier, direction, headline = rng.choice(MARKET_EVENTS)
    return MarketEvent(tier, direction * rng.randint(*EVENT_PERCENT), headline)


def apply_event(prices: Mapping[str, int], event: MarketEvent) -> Prices:
    tier = TIER_BY_KEY[event.tier]
    changed = dict(prices)
    changed[tier.key] = clamp_price(tier, prices.get(tier.key, tier.price) * (1 + event.percent / 100))
    return changed


def next_tick(previous: Tick | None, rng: random.Random, doge_change: float | None, now: datetime.datetime) -> Tick:
    if previous is None:
        return Tick(1, now, {tier.key: tier.price for tier in TIERS}, None, doge_change)
    prices = step_prices(previous.prices, rng, doge_change)
    event = roll_event(rng)
    if event is not None:
        prices = apply_event(prices, event)
    return Tick(previous.number + 1, now, prices, event, doge_change)


def sparkline(values: Sequence[int]) -> str:
    if not values:
        return ""
    low, high = min(values), max(values)
    if high == low:
        return SPARK_BLOCKS[3] * len(values)
    top = len(SPARK_BLOCKS) - 1
    return "".join(SPARK_BLOCKS[round((value - low) / (high - low) * top)] for value in values)


def change_percent(now: int, before: int) -> float:
    return (now - before) / before * 100 if before else 0.0


async def open_wallet(conn: Conn, user_id: int, now: datetime.datetime) -> asyncpg.Record:
    starter = await conn.fetchval(
        "WITH created AS (INSERT INTO economy_wallets (user_id, balance, created_at) VALUES ($1, $2, $3)"
        " ON CONFLICT (user_id) DO NOTHING RETURNING user_id)"
        " INSERT INTO economy_sporks (user_id, tier, durability, acquired_at)"
        " SELECT user_id, $4, $5, $3 FROM created RETURNING id",
        user_id,
        STARTING_BALANCE,
        now,
        STARTER_TIER,
        TIER_BY_KEY[STARTER_TIER].durability,
    )
    if starter is not None:
        await conn.execute("UPDATE economy_wallets SET equipped_id = $2 WHERE user_id = $1", user_id, starter)
    row = await conn.fetchrow("SELECT * FROM economy_wallets WHERE user_id = $1 FOR UPDATE", user_id)
    return cast("asyncpg.Record", row)


async def load_sporks(conn: Conn | asyncpg.Pool, user_id: int) -> list[Spork]:
    rows = await conn.fetch("SELECT id, tier, durability FROM economy_sporks WHERE user_id = $1 ORDER BY id", user_id)
    return [Spork(row["id"], row["tier"], row["durability"]) for row in rows]


async def add_spork(conn: Conn, user_id: int, kind: str, now: datetime.datetime) -> Spork:
    durability = TIER_BY_KEY[kind].durability if kind in TIER_BY_KEY else None
    spork_id = await conn.fetchval(
        "INSERT INTO economy_sporks (user_id, tier, durability, acquired_at) VALUES ($1, $2, $3, $4) RETURNING id",
        user_id,
        kind,
        durability,
        now,
    )
    return Spork(cast("int", spork_id), kind, durability)


async def change_balance(conn: Conn, user_id: int, delta: int) -> int:
    # the row's check constraint raises before a balance can go below zero
    balance = await conn.fetchval(
        "UPDATE economy_wallets SET balance = balance + $2 WHERE user_id = $1 RETURNING balance", user_id, delta
    )
    return cast("int", balance)


async def equip_best(conn: Conn, user_id: int) -> Spork | None:
    best = best_spork(await load_sporks(conn, user_id))
    await conn.execute("UPDATE economy_wallets SET equipped_id = $2 WHERE user_id = $1", user_id, best.id if best else None)
    return best


def check_drawer(row: asyncpg.Record, now: datetime.datetime) -> None:
    if row["drawer_until"] is not None and row["drawer_until"] > now:
        raise EconomyError("drawer", when=row["drawer_until"])


def check_wait(last: datetime.datetime | None, cooldown: datetime.timedelta, now: datetime.datetime, code: str) -> None:
    if last is not None and last + cooldown > now:
        raise EconomyError(code, when=last + cooldown)


async def has_room(conn: Conn, user_id: int) -> bool:
    held = await conn.fetchval("SELECT count(*) FROM economy_sporks WHERE user_id = $1", user_id)
    return cast("int", held) < DRAWER_SIZE


async def gift(conn: Conn, row: asyncpg.Record, kind: str, now: datetime.datetime) -> Spork | None:
    # a spork that turned up for free, if the drawer has room; none in hand means it goes straight there
    if not await has_room(conn, row["user_id"]):
        return None
    found = await add_spork(conn, row["user_id"], kind, now)
    if row["equipped_id"] is None:
        await equip_best(conn, row["user_id"])
    return found


class EconomyStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def wallet(self, user_id: int, now: datetime.datetime, *, create: bool = True) -> Wallet | None:
        if not create:
            row = await self.pool.fetchrow("SELECT * FROM economy_wallets WHERE user_id = $1", user_id)
            return Wallet.from_row(row, await load_sporks(self.pool, user_id)) if row else None
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            return Wallet.from_row(row, await load_sporks(conn, user_id))

    async def claim_daily(self, user_id: int, now: datetime.datetime, rng: random.Random) -> DailyResult:
        today = now.date()
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            if row["daily_on"] == today:
                tomorrow = datetime.datetime.combine(today + datetime.timedelta(days=1), datetime.time(), datetime.UTC)
                raise EconomyError("daily_wait", when=tomorrow)
            streak, reset = streak_after(row["daily_on"], today, row["daily_streak"])
            amount = daily_amount(streak, rng)
            balance = await conn.fetchval(
                "UPDATE economy_wallets SET balance = balance + $2, daily_streak = $3, daily_on = $4"
                " WHERE user_id = $1 RETURNING balance",
                user_id,
                amount,
                streak,
                today,
            )
        return DailyResult(amount, streak, row["daily_streak"], reset, balance)

    async def mine(self, user_id: int, now: datetime.datetime, rng: random.Random) -> MineResult:
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            spork: Spork | None = None
            snapped = False
            if row["equipped_id"] is not None:
                found = await conn.fetchrow(
                    "SELECT id, tier, durability FROM economy_sporks WHERE id = $1 AND user_id = $2",
                    row["equipped_id"],
                    user_id,
                )
                if found is not None and found["tier"] in TIER_BY_KEY:
                    spork = Spork(found["id"], found["tier"], found["durability"])
            amount, jackpot = mine_amount(spork, rng)
            if spork is not None and spork.durability is not None:
                left = spork.durability - 1
                spork = Spork(spork.id, spork.kind, left)
                if left <= 0:
                    snapped = True
                    await conn.execute("DELETE FROM economy_sporks WHERE id = $1", spork.id)
                    await equip_best(conn, user_id)
                else:
                    await conn.execute("UPDATE economy_sporks SET durability = $2 WHERE id = $1", spork.id, left)
            balance = await conn.fetchval(
                "UPDATE economy_wallets SET balance = balance + $2, mined_at = $3 WHERE user_id = $1 RETURNING balance",
                user_id,
                amount,
                now,
            )
        return MineResult(amount, spork, snapped, jackpot, balance)

    async def search(self, user_id: int, now: datetime.datetime, rng: random.Random) -> SearchResult:
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            check_wait(row["searched_at"], SEARCH_COOLDOWN, now, "search_wait")
            change, kind = search_roll(row["balance"], rng)
            found = await gift(conn, row, kind, now) if kind is not None else None
            balance = await conn.fetchval(
                "UPDATE economy_wallets SET balance = balance + $2, searched_at = $3 WHERE user_id = $1 RETURNING balance",
                user_id,
                change,
                now,
            )
        return SearchResult(abs(change), change < 0, found, balance)

    async def hack(self, user_id: int, now: datetime.datetime, rng: random.Random) -> HackResult:
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            check_wait(row["hacked_at"], HACK_COOLDOWN, now, "hack_wait")
            if row["balance"] < HACK_MIN:
                raise EconomyError("hack_poor", low=doge(HACK_MIN))
            hacker = Wallet.from_row(row, await load_sporks(conn, user_id))
            success, amount = hack_roll(row["balance"], hacker.superpowers, rng)
            balance = await conn.fetchval(
                "UPDATE economy_wallets SET balance = balance + $2, hacked_at = $3 WHERE user_id = $1 RETURNING balance",
                user_id,
                amount if success else -amount,
                now,
            )
        return HackResult(success, amount, balance)

    async def beg(self, user_id: int, now: datetime.datetime, rng: random.Random) -> BegResult:
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            check_wait(row["begged_at"], BEG_COOLDOWN, now, "beg_wait")
            amount, given = beg_roll(rng)
            found = await gift(conn, row, STARTER_TIER, now) if given else None
            balance = await conn.fetchval(
                "UPDATE economy_wallets SET balance = balance + $2, begged_at = $3 WHERE user_id = $1 RETURNING balance",
                user_id,
                amount,
                now,
            )
        return BegResult(amount, found, balance)

    async def equip(self, user_id: int, spork_id: int, now: datetime.datetime) -> Wallet:
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            sporks = await load_sporks(conn, user_id)
            chosen = next((spork for spork in sporks if spork.id == spork_id and not spork.cursed), None)
            if chosen is None:
                raise EconomyError("spork_gone")
            row = await conn.fetchrow(
                "UPDATE economy_wallets SET equipped_id = $2 WHERE user_id = $1 RETURNING *", user_id, chosen.id
            )
            return Wallet.from_row(row, sporks)

    async def buy(
        self, user_id: int, kind: str, count: int, prices: Mapping[str, int], now: datetime.datetime
    ) -> TradeResult:
        tier = TIER_BY_KEY.get(kind)
        if tier is None or not tier.buyable:
            raise EconomyError("not_buyable")
        if not 1 <= count <= TRADE_MAX:
            raise EconomyError("trade_range", most=TRADE_MAX)
        cost = prices.get(kind, tier.price) * count
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            held = await conn.fetchval("SELECT count(*) FROM economy_sporks WHERE user_id = $1", user_id)
            if held + count > DRAWER_SIZE:
                raise EconomyError("drawer_full", size=DRAWER_SIZE)
            if row["balance"] < cost:
                raise EconomyError("broke", balance=doge(row["balance"]))
            for _ in range(count):
                await add_spork(conn, user_id, kind, now)
            if row["equipped_id"] is None:
                await equip_best(conn, user_id)
            balance = await change_balance(conn, user_id, -cost)
        return TradeResult(kind, count, cost, balance)

    async def sell(
        self, user_id: int, kind: str, count: int, prices: Mapping[str, int], now: datetime.datetime
    ) -> TradeResult:
        if kind not in TIER_BY_KEY or TIER_BY_KEY[kind].hidden:
            raise EconomyError("not_sellable")
        if not 1 <= count <= TRADE_MAX:
            raise EconomyError("trade_range", most=TRADE_MAX)
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            owned = [spork for spork in await load_sporks(conn, user_id) if spork.kind == kind]
            if len(owned) < count:
                raise EconomyError("sell_short", count=count_of(len(owned), kind))
            # the spare ones go first, freshest first, so a sale fetches the most
            owned.sort(key=lambda spork: (spork.id == row["equipped_id"], -(spork.durability or 0)))
            sold = owned[:count]
            amount = sell_value(sold, prices)
            await conn.execute("DELETE FROM economy_sporks WHERE id = ANY($1::bigint[])", [spork.id for spork in sold])
            if any(spork.id == row["equipped_id"] for spork in sold):
                await equip_best(conn, user_id)
            balance = await change_balance(conn, user_id, amount)
        return TradeResult(kind, count, amount, balance)

    async def sell_spares(self, user_id: int, prices: Mapping[str, int], now: datetime.datetime) -> TradeResult:
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            sold = spares(await load_sporks(conn, user_id), row["equipped_id"])
            if not sold:
                raise EconomyError("sell_none")
            amount = sell_value(sold, prices)
            await conn.execute("DELETE FROM economy_sporks WHERE id = ANY($1::bigint[])", [spork.id for spork in sold])
            balance = await change_balance(conn, user_id, amount)
        return TradeResult("", len(sold), amount, balance)

    async def forge(self, user_id: int, kind: str, now: datetime.datetime, rng: random.Random) -> ForgeResult:
        if kind == SECRET_RECIPE.tier:
            return await self.forge_secret(user_id, now)
        recipe = RECIPE_BY_TIER.get(kind)
        if recipe is None:
            raise EconomyError("forge_top")
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            owned = [spork for spork in await load_sporks(conn, user_id) if spork.kind == kind]
            if len(owned) < FORGE_INPUTS:
                raise EconomyError("forge_short", need=count_of(FORGE_INPUTS, kind), count=len(owned))
            if row["balance"] < recipe.fee:
                raise EconomyError("broke", balance=doge(row["balance"]))
            # the spares and the most worn burn first; the forge never cares how used they were
            owned.sort(key=lambda spork: (spork.id == row["equipped_id"], spork.durability or 0))
            burned = owned[:FORGE_INPUTS]
            await conn.execute("DELETE FROM economy_sporks WHERE id = ANY($1::bigint[])", [spork.id for spork in burned])
            result = recipe.result if rng.random() < recipe.odds else roll_cursed(rng).key
            made = await add_spork(conn, user_id, result, now)
            was_equipped = any(spork.id == row["equipped_id"] for spork in burned)
            if was_equipped or row["equipped_id"] is None:
                await equip_best(conn, user_id)
            balance = await change_balance(conn, user_id, -recipe.fee)
        return ForgeResult(recipe, made, balance)

    async def forge_secret(self, user_id: int, now: datetime.datetime) -> ForgeResult:
        recipe = SECRET_RECIPE
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            row = await open_wallet(conn, user_id, now)
            check_drawer(row, now)
            sporks = await load_sporks(conn, user_id)
            burned: list[Spork] = []
            for kind in SECRET_INPUTS:
                found = next((spork for spork in sporks if spork.kind == kind), None)
                if found is None:
                    # it answers like any spoon until every piece is there
                    raise EconomyError("forge_top")
                burned.append(found)
            if row["balance"] < recipe.fee:
                raise EconomyError("broke", balance=doge(row["balance"]))
            await conn.execute("DELETE FROM economy_sporks WHERE id = ANY($1::bigint[])", [spork.id for spork in burned])
            made = await add_spork(conn, user_id, recipe.result, now)
            await conn.execute("UPDATE economy_wallets SET equipped_id = $2 WHERE user_id = $1", user_id, made.id)
            balance = await change_balance(conn, user_id, -recipe.fee)
        return ForgeResult(recipe, made, balance)

    async def pay(self, sender_id: int, recipient_id: int, amount: int, now: datetime.datetime) -> PayResult:
        if sender_id == recipient_id:
            raise EconomyError("pay_self")
        low, high = PAY_RANGE
        if not low <= amount <= high:
            raise EconomyError("pay_range", low=doge(low), high=doge(high))
        tax = pay_tax(amount)
        async with wallet_locks.hold(sender_id, recipient_id), self.pool.acquire() as conn, conn.transaction():
            rows = {user_id: await open_wallet(conn, user_id, now) for user_id in sorted((sender_id, recipient_id))}
            sender = rows[sender_id]
            check_drawer(sender, now)
            if sender["balance"] < amount:
                raise EconomyError("broke", balance=doge(sender["balance"]))
            balance = await change_balance(conn, sender_id, -amount)
            await change_balance(conn, recipient_id, amount - tax)
        return PayResult(amount, tax, balance)

    async def yoink(
        self, thief_id: int, target_id: int, prices: Mapping[str, int], now: datetime.datetime, rng: random.Random
    ) -> YoinkResult:
        if thief_id == target_id:
            raise EconomyError("yoink_self")
        async with wallet_locks.hold(thief_id, target_id), self.pool.acquire() as conn, conn.transaction():
            target_row = await conn.fetchrow("SELECT user_id FROM economy_wallets WHERE user_id = $1", target_id)
            if target_row is None:
                raise EconomyError("no_wallet")
            rows = {user_id: await open_wallet(conn, user_id, now) for user_id in sorted((thief_id, target_id))}
            thief, target = rows[thief_id], rows[target_id]
            check_drawer(thief, now)
            check_wait(thief["yoink_tried_at"], YOINK_COOLDOWN, now, "yoink_wait")
            if target["drawer_until"] is not None and target["drawer_until"] > now:
                raise EconomyError("yoink_drawer")
            if target["yoinked_at"] is not None and target["yoinked_at"] + YOINK_SHIELD > now:
                raise EconomyError("yoink_shield", when=target["yoinked_at"] + YOINK_SHIELD)
            if thief["balance"] < YOINK_MIN:
                raise EconomyError("yoink_poor", low=doge(YOINK_MIN))
            if target["balance"] < YOINK_MIN:
                raise EconomyError("yoink_broke")
            mark = Wallet.from_row(target, await load_sporks(conn, target_id))
            if mark.superpowers:
                raise EconomyError("yoink_umbleh")
            crook = Wallet.from_row(thief, await load_sporks(conn, thief_id))
            await conn.execute("UPDATE economy_wallets SET yoink_tried_at = $2 WHERE user_id = $1", thief_id, now)
            if crook.superpowers or rng.random() < yoink_odds(crook.net_worth(prices), mark.net_worth(prices)):
                taken = yoink_take(target["balance"], rng)
                await conn.execute(
                    "UPDATE economy_wallets SET balance = balance - $2, yoinked_at = $3 WHERE user_id = $1",
                    target_id,
                    taken,
                    now,
                )
                return YoinkResult(True, taken, None, await change_balance(conn, thief_id, taken))
            fine = yoink_fine(thief["balance"])
            until = now + DRAWER_TIME
            balance = await conn.fetchval(
                "UPDATE economy_wallets SET balance = balance - $2, drawer_until = $3 WHERE user_id = $1 RETURNING balance",
                thief_id,
                fine,
                until,
            )
            await change_balance(conn, target_id, fine)
            return YoinkResult(False, fine, until, balance)

    async def leaderboard(self, user_ids: Sequence[int], limit: int) -> list[tuple[int, int]]:
        # (user id, balance), richest first
        rows = await self.pool.fetch(
            "SELECT user_id, balance FROM economy_wallets WHERE user_id = ANY($1::bigint[])"
            " ORDER BY balance DESC, user_id LIMIT $2",
            list(user_ids),
            limit,
        )
        return [(row["user_id"], row["balance"]) for row in rows]

    async def ticks(self, limit: int) -> list[Tick]:
        rows = await self.pool.fetch("SELECT * FROM economy_ticks ORDER BY tick DESC LIMIT $1", limit)
        return [Tick.from_row(row) for row in reversed(rows)]

    async def add_tick(self, tick: Tick) -> bool:
        event = tick.event
        status = await self.pool.execute(
            "INSERT INTO economy_ticks (tick, at, prices, event, event_tier, event_percent, doge_change)"
            " VALUES ($1, $2, $3::jsonb, $4, $5, $6, $7) ON CONFLICT (tick) DO NOTHING",
            tick.number,
            tick.at,
            json.dumps(tick.prices),
            event.headline if event else None,
            event.tier if event else None,
            event.percent if event else None,
            tick.doge_change,
        )
        return status.endswith("1")

    async def prune_ticks(self, keep: int) -> int:
        status = await self.pool.execute(
            "DELETE FROM economy_ticks WHERE tick <= (SELECT max(tick) FROM economy_ticks) - $1", keep
        )
        return int(status.split()[-1])
