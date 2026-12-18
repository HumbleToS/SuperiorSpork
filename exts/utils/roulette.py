from __future__ import annotations

import datetime
import hashlib
import hmac
import itertools
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from .economy import EconomyError, add_spork, change_balance, check_drawer, doge, open_wallet, wallet_locks
from .tuning import MAX_BET, MAX_ROUND, MIN_BET, PAYOUTS

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    import asyncpg

    from .economy import Conn

WHEEL: tuple[int, ...] = (
    0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10,
    5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26,
)  # fmt: skip
RED: frozenset[int] = frozenset({1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36})
BLACK: frozenset[int] = frozenset(range(1, 37)) - RED
POCKETS = len(WHEEL)
ACCEPT_BELOW = 256 - 256 % POCKETS  # bytes at or above this are rejected, so every pocket gets exactly six byte values
COMMEMORATIVE = "plastic"  # a straight-up win on the Ð pocket also earns one of these
Colour = Literal["zero", "red", "black"]
Status = Literal["betting", "settled", "closed", "refunded"]

OUTSIDE: dict[str, tuple[str, str, frozenset[int]]] = {
    "red": ("red", "Red", RED),
    "black": ("black", "Black", BLACK),
    "odd": ("odd", "Odd", frozenset(range(1, 37, 2))),
    "even": ("even", "Even", frozenset(range(2, 37, 2))),
    "low": ("low", "1-18", frozenset(range(1, 19))),
    "high": ("high", "19-36", frozenset(range(19, 37))),
    "dozen1": ("dozen", "1st 12", frozenset(range(1, 13))),
    "dozen2": ("dozen", "2nd 12", frozenset(range(13, 25))),
    "dozen3": ("dozen", "3rd 12", frozenset(range(25, 37))),
    "column1": ("column", "Col 1", frozenset(range(1, 37, 3))),
    "column2": ("column", "Col 2", frozenset(range(2, 37, 3))),
    "column3": ("column", "Col 3", frozenset(range(3, 37, 3))),
}
INSIDE_NAMES: dict[str, str] = {
    "straight": "Straight",
    "split": "Split",
    "street": "Street",
    "corner": "Corner",
    "six_line": "Six line",
}
INSIDE_SIZES: dict[str, int] = {"straight": 1, "split": 2, "street": 3, "corner": 4, "six_line": 6}
SHAPES: dict[int, str] = {size: kind for kind, size in INSIDE_SIZES.items()}


def colour(number: int) -> Colour:
    if number == 0:
        return "zero"
    return "red" if number in RED else "black"


def describe(number: int) -> str:
    return "0, the Ð pocket" if number == 0 else f"{number} {colour(number)}"


def _table_bets() -> dict[str, frozenset[tuple[int, ...]]]:
    # the layout: columns of three, 1 at the bottom of the first and 36 at the top of the last, zero at the left
    splits = {(n, n + 1) for n in range(1, 37) if n % 3}
    splits |= {(n, n + 3) for n in range(1, 34)}
    splits |= {(0, 1), (0, 2), (0, 3)}
    streets = {(n, n + 1, n + 2) for n in range(1, 37, 3)} | {(0, 1, 2), (0, 2, 3)}
    corners = {(n, n + 1, n + 3, n + 4) for n in range(1, 33) if n % 3} | {(0, 1, 2, 3)}
    six_lines = {tuple(range(n, n + 6)) for n in range(1, 32, 3)}
    return {
        "straight": frozenset((n,) for n in range(37)),
        "split": frozenset(splits),
        "street": frozenset(streets),
        "corner": frozenset(corners),
        "six_line": frozenset(six_lines),
    }


TABLE_BETS = _table_bets()


@dataclass(frozen=True)
class Bet:
    kind: str  # a PAYOUTS key
    numbers: tuple[int, ...]  # every number it covers, ascending
    amount: int

    @property
    def spot(self) -> tuple[str, tuple[int, ...]]:
        return self.kind, self.numbers

    @property
    def label(self) -> str:
        return spot_label(self.kind, self.numbers)

    def payout(self, result: int) -> int:
        # the stake comes back with the winnings; a miss returns nothing
        return self.amount * (PAYOUTS[self.kind] + 1) if result in self.numbers else 0


def spot_label(kind: str, numbers: tuple[int, ...]) -> str:
    if kind in INSIDE_NAMES:
        if kind == "straight":
            return str(numbers[0])
        if kind == "six_line":
            return f"Six line {numbers[0]}-{numbers[-1]}"
        return f"{INSIDE_NAMES[kind]} {'/'.join(map(str, numbers))}"
    return next(label for key, label, covered in OUTSIDE.values() if key == kind and tuple(sorted(covered)) == numbers)


def outside_bet(key: str, amount: int) -> Bet:
    kind, _, numbers = OUTSIDE[key]
    return Bet(kind, tuple(sorted(numbers)), amount)


def parse_numbers(text: str) -> list[int]:
    words = [word for word in re.split(r"[\s,/&+-]+", text.strip()) if word]
    if not words or not all(word.isdigit() for word in words):
        raise EconomyError("bet_numbers")
    numbers = [int(word) for word in words]
    if any(number > 36 for number in numbers):
        raise EconomyError("bet_range")
    if len(set(numbers)) != len(numbers):
        raise EconomyError("bet_repeat")
    return numbers


def street_of(number: int) -> tuple[int, ...]:
    start = (number - 1) // 3 * 3 + 1
    return start, start + 1, start + 2


def inside_bet(kind: str, numbers: Sequence[int], amount: int) -> Bet:
    picked = tuple(sorted(numbers))
    if kind == "street" and len(picked) == 1 and picked[0] > 0:
        picked = street_of(picked[0])
    if kind == "six_line" and len(picked) == 2 and 0 not in picked:
        first, second = sorted((street_of(picked[0]), street_of(picked[1])))
        if second[0] - first[0] == 3:
            picked = first + second
    if kind == "straight" and len(picked) != 1:
        raise EconomyError("straight_one")
    if kind == "split":
        if len(picked) != 2:
            raise EconomyError("split_two")
        if picked not in TABLE_BETS["split"]:
            raise EconomyError("split_touch", low=picked[0], high=picked[1])
    if kind == "street" and picked not in TABLE_BETS["street"]:
        raise EconomyError("street_row")
    if kind == "corner":
        if len(picked) != 4:
            raise EconomyError("corner_four")
        if picked not in TABLE_BETS["corner"]:
            raise EconomyError("corner_square")
    if kind == "six_line" and picked not in TABLE_BETS["six_line"]:
        raise EconomyError("six_line_rows")
    if kind not in TABLE_BETS or picked not in TABLE_BETS[kind]:
        raise EconomyError("bet_numbers")
    return Bet(kind, picked, amount)


def pick_bet(text: str, amount: int) -> Bet:
    # the bet type comes from how many numbers there are, and "7-12" or "7 to 12" is every number in between
    run = re.fullmatch(r"\s*(\d{1,2})\s*(?:-|to)\s*(\d{1,2})\s*", text)
    if run is not None and int(run[1]) < int(run[2]) <= 36:
        numbers = list(range(int(run[1]), int(run[2]) + 1))
    else:
        numbers = parse_numbers(text)
    kind = SHAPES.get(len(numbers))
    if kind is None:
        raise EconomyError("bet_shape")
    return inside_bet(kind, numbers, amount)


def merge(bets: Iterable[Bet]) -> list[Bet]:
    # adds up bets on the same spot, in the order the spots were first played
    totals: dict[tuple[str, tuple[int, ...]], int] = {}
    for bet in bets:
        totals[bet.spot] = totals.get(bet.spot, 0) + bet.amount
    return [Bet(kind, numbers, amount) for (kind, numbers), amount in totals.items()]


def check_limits(current: Sequence[Bet], new: Sequence[Bet]) -> None:
    if any(bet.amount < MIN_BET for bet in new):
        raise EconomyError("bet_min", low=doge(MIN_BET))
    if any(bet.amount > MAX_BET for bet in merge([*current, *new])):
        raise EconomyError("bet_max", high=doge(MAX_BET))
    if sum(bet.amount for bet in current) + sum(bet.amount for bet in new) > MAX_ROUND:
        raise EconomyError("round_max", high=doge(MAX_ROUND))


def seed_hash(seed: bytes) -> str:
    return hashlib.sha256(seed).hexdigest()


def spin(seed: bytes, round_id: int) -> int:
    # HMAC-SHA256(seed, "round:counter"), the first byte under 222, mod 37: every pocket gets 6 of the 222
    for counter in itertools.count():
        digest = hmac.new(seed, f"{round_id}:{counter}".encode(), hashlib.sha256).digest()
        for byte in digest:
            if byte < ACCEPT_BELOW:
                return byte % POCKETS
    raise AssertionError("unreachable")


@dataclass(frozen=True)
class PlacedBet:
    user_id: int
    bet: Bet


@dataclass(frozen=True)
class Settlement:
    result: int
    staked: dict[int, int]
    returned: dict[int, int]
    commemorative: frozenset[int]

    def net(self, user_id: int) -> int:
        return self.returned.get(user_id, 0) - self.staked.get(user_id, 0)


@dataclass(frozen=True)
class OpenRound:
    id: int
    guild_id: int
    channel_id: int
    message_id: int | None


def _bet(row: asyncpg.Record) -> Bet:
    return Bet(row["kind"], tuple(row["numbers"]), row["amount"])


class RouletteStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def open_round(self, guild_id: int, channel_id: int, opener_id: int, seed: bytes, now: datetime.datetime) -> int:
        return await self.pool.fetchval(
            "INSERT INTO roulette_rounds (guild_id, channel_id, opener_id, seed, opened_at) VALUES ($1, $2, $3, $4, $5)"
            " RETURNING id",
            guild_id,
            channel_id,
            opener_id,
            seed,
            now,
        )

    async def set_message(self, round_id: int, message_id: int) -> None:
        await self.pool.execute("UPDATE roulette_rounds SET message_id = $2 WHERE id = $1", round_id, message_id)

    async def _betting(self, conn: Conn, round_id: int) -> None:
        # FOR SHARE: settling takes the row for update, so it waits for every bet already being placed
        status = await conn.fetchval("SELECT status FROM roulette_rounds WHERE id = $1 FOR SHARE", round_id)
        if status != "betting":
            raise EconomyError("bets_closed")

    async def _mine(self, conn: Conn, round_id: int, user_id: int) -> list[Bet]:
        rows = await conn.fetch(
            "SELECT kind, numbers, amount FROM roulette_bets WHERE round_id = $1 AND user_id = $2 ORDER BY id",
            round_id,
            user_id,
        )
        return [_bet(row) for row in rows]

    async def place(self, round_id: int, user_id: int, bets: Sequence[Bet], now: datetime.datetime) -> int:
        # all at once or not at all; returns the balance left
        cost = sum(bet.amount for bet in bets)
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            await self._betting(conn, round_id)
            wallet = await open_wallet(conn, user_id, now)
            check_drawer(wallet, now)
            check_limits(await self._mine(conn, round_id, user_id), bets)
            if wallet["balance"] < cost:
                raise EconomyError("broke", balance=doge(wallet["balance"]))
            balance = await change_balance(conn, user_id, -cost)
            await conn.executemany(
                "INSERT INTO roulette_bets (round_id, user_id, kind, numbers, amount) VALUES ($1, $2, $3, $4, $5)",
                [(round_id, user_id, bet.kind, list(bet.numbers), bet.amount) for bet in bets],
            )
        return balance

    async def undo(self, round_id: int, user_id: int) -> tuple[Bet | None, int]:
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            await self._betting(conn, round_id)
            row = await conn.fetchrow(
                "DELETE FROM roulette_bets WHERE id = (SELECT max(id) FROM roulette_bets WHERE round_id = $1"
                " AND user_id = $2) RETURNING kind, numbers, amount",
                round_id,
                user_id,
            )
            if row is None:
                wallet = await open_wallet(conn, user_id, datetime.datetime.now(datetime.UTC))
                return None, wallet["balance"]
            bet = _bet(row)
            return bet, await change_balance(conn, user_id, bet.amount)

    async def clear(self, round_id: int, user_id: int) -> tuple[int, int]:
        # (refunded, balance after)
        async with wallet_locks.hold(user_id), self.pool.acquire() as conn, conn.transaction():
            await self._betting(conn, round_id)
            refund = await conn.fetchval(
                "WITH gone AS (DELETE FROM roulette_bets WHERE round_id = $1 AND user_id = $2 RETURNING amount)"
                " SELECT coalesce(sum(amount), 0)::bigint FROM gone",
                round_id,
                user_id,
            )
            wallet = await open_wallet(conn, user_id, datetime.datetime.now(datetime.UTC))
            if not refund:
                return 0, wallet["balance"]
            return refund, await change_balance(conn, user_id, refund)

    async def bets(self, round_id: int) -> list[PlacedBet]:
        rows = await self.pool.fetch(
            "SELECT user_id, kind, numbers, amount FROM roulette_bets WHERE round_id = $1 ORDER BY id", round_id
        )
        return [PlacedBet(row["user_id"], _bet(row)) for row in rows]

    async def settle(self, round_id: int, result: int, now: datetime.datetime) -> Settlement | None:
        # None when the round was already closed
        async with self.pool.acquire() as conn, conn.transaction():
            settled = await conn.fetchval(
                "UPDATE roulette_rounds SET status = 'settled', result = $2, settled_at = $3"
                " WHERE id = $1 AND status = 'betting' RETURNING id",
                round_id,
                result,
                now,
            )
            if settled is None:
                return None
            rows = await conn.fetch(
                "SELECT id, user_id, kind, numbers, amount FROM roulette_bets WHERE round_id = $1 ORDER BY id", round_id
            )
            if not rows:
                await conn.execute("UPDATE roulette_rounds SET status = 'closed' WHERE id = $1", round_id)
                return Settlement(result, {}, {}, frozenset())
            staked: dict[int, int] = {}
            returned: dict[int, int] = {}
            commemorative: set[int] = set()
            payouts: list[tuple[int, int]] = []
            for row in rows:
                bet = _bet(row)
                won = bet.payout(result)
                payouts.append((row["id"], won))
                staked[row["user_id"]] = staked.get(row["user_id"], 0) + bet.amount
                returned[row["user_id"]] = returned.get(row["user_id"], 0) + won
                if won and bet.kind == "straight" and result == 0:
                    commemorative.add(row["user_id"])
            await conn.executemany("UPDATE roulette_bets SET payout = $2 WHERE id = $1", payouts)
            for user_id in sorted(returned):
                if returned[user_id]:
                    await change_balance(conn, user_id, returned[user_id])
            for user_id in sorted(commemorative):
                await add_spork(conn, user_id, COMMEMORATIVE, now)
        return Settlement(result, staked, returned, frozenset(commemorative))

    async def refund_open(self, round_id: int | None = None) -> list[OpenRound]:
        # every round still taking bets, or just the one
        async with self.pool.acquire() as conn, conn.transaction():
            rows = await conn.fetch(
                "UPDATE roulette_rounds SET status = 'refunded' WHERE status = 'betting' AND ($1::bigint IS NULL OR id = $1)"
                " RETURNING id, guild_id, channel_id, message_id",
                round_id,
            )
            if not rows:
                return []
            refunds = await conn.fetch(
                "SELECT user_id, sum(amount)::bigint AS total FROM roulette_bets WHERE round_id = ANY($1::bigint[])"
                " GROUP BY user_id ORDER BY user_id",
                [row["id"] for row in rows],
            )
            for refund in refunds:
                await change_balance(conn, refund["user_id"], refund["total"])
        return [OpenRound(row["id"], row["guild_id"], row["channel_id"], row["message_id"]) for row in rows]

    async def history(self, channel_id: int, limit: int) -> list[int]:
        # newest first
        rows = await self.pool.fetch(
            "SELECT result FROM roulette_rounds WHERE channel_id = $1 AND status = 'settled' ORDER BY id DESC LIMIT $2",
            channel_id,
            limit,
        )
        return [row["result"] for row in rows]

    async def last_bets(self, channel_id: int, user_id: int, before_round: int) -> list[Bet]:
        rows = await self.pool.fetch(
            "SELECT kind, numbers, amount FROM roulette_bets WHERE user_id = $2 AND round_id = ("
            " SELECT max(b.round_id) FROM roulette_bets AS b JOIN roulette_rounds AS r ON r.id = b.round_id"
            " WHERE r.channel_id = $1 AND b.user_id = $2 AND r.status = 'settled' AND r.id < $3) ORDER BY id",
            channel_id,
            user_id,
            before_round,
        )
        return [_bet(row) for row in rows]

    async def round(self, round_id: int) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            "SELECT id, guild_id, seed, status, result FROM roulette_rounds WHERE id = $1", round_id
        )

    async def prune(self, before: datetime.datetime) -> int:
        status = await self.pool.execute("DELETE FROM roulette_rounds WHERE status <> 'betting' AND opened_at < $1", before)
        return int(status.split()[-1])

    async def purge_guild(self, guild_id: int) -> None:
        await self.pool.execute("DELETE FROM roulette_rounds WHERE guild_id = $1 AND status <> 'betting'", guild_id)
