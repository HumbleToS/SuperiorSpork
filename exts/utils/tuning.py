from __future__ import annotations

import datetime
from dataclasses import dataclass

COMMAND_COOLDOWN = 3.0  # seconds per user on every economy and roulette command
PRESS_COOLDOWN = 1.0  # seconds per user between card buttons
STARTING_BALANCE = 10_000
DRAWER_SIZE = 60  # sporks one person can hold, cursed ones included
TOP_SIZE = 10
EGG_ODDS = 500  # one line in this many is an easter egg


@dataclass(frozen=True)
class Tier:
    key: str
    name: str
    short: str
    multiplier: float
    durability: int | None  # mines before it snaps; None never snaps
    price: int  # the exchange's anchor; prices wander around it
    buyable: bool = True
    hidden: bool = False  # never listed on the exchange


@dataclass(frozen=True)
class Cursed:
    key: str
    name: str
    weight: int


@dataclass(frozen=True)
class Recipe:
    tier: str  # burned FORGE_INPUTS at a time
    result: str
    fee: int
    odds: float


TIERS: tuple[Tier, ...] = (
    Tier("plastic", "Plastic Spork", "Plastic", 1.0, 20, 1_500),
    Tier("bamboo", "Bamboo Spork", "Bamboo", 1.6, 40, 4_500),
    Tier("stainless", "Stainless Spork", "Stainless", 2.5, 70, 13_750),
    Tier("titanium", "Titanium Spork", "Titanium", 4.0, 120, 40_000),
    Tier("gold", "Gold-Plated Spork", "Gold-Plated", 7.0, 160, 120_000),
    Tier("superior", "Superior Spork", "Superior", 12.0, None, 1_000_000, buyable=False),
    Tier("umbleh", "umbleh's Spork", "umbleh's", 30.0, None, 5_000_000, buyable=False, hidden=True),
)
CURSED: tuple[Cursed, ...] = (
    Cursed("foon", "Foon", 45),
    Cursed("knork", "Knork", 45),
    Cursed("spoon", "Spoon", 10),
)
TIER_BY_KEY: dict[str, Tier] = {tier.key: tier for tier in TIERS}
CURSED_BY_KEY: dict[str, Cursed] = {item.key: item for item in CURSED}
STARTER_TIER = "plastic"

RANKS: tuple[tuple[int, str], ...] = (
    (0, "Plastic Peasant"),
    (50_000, "Bamboo Bro"),
    (150_000, "Stainless Stakeholder"),
    (375_000, "Titanium Tycoon"),
    (1_000_000, "Gold-Plated Baron"),
    (2_500_000, "Superior Sovereign"),
    (6_250_000, "Spork Supremacist"),
)

DAILY_RANGE = (2_500, 6_250)
STREAK_BONUS = 375  # per day of streak after the first
STREAK_BONUS_DAYS = 14  # so the bonus tops out at 5,250
STREAK_FLAME = 7  # the daily banner lights its flame from this streak on

MINE_RANGE = (99, 350)  # before the spork's multiplier
HANDS_YIELD = 25
JACKPOT_ODDS = 25  # one mine in this many pays JACKPOT_TIMES over
JACKPOT_TIMES = 5

FORGE_INPUTS = 3
RECIPES: tuple[Recipe, ...] = (
    Recipe("plastic", "bamboo", 1_000, 0.70),
    Recipe("bamboo", "stainless", 3_000, 0.60),
    Recipe("stainless", "titanium", 8_750, 0.50),
    Recipe("titanium", "gold", 25_000, 0.40),
    Recipe("gold", "superior", 100_000, 0.04),
)
RECIPE_BY_TIER: dict[str, Recipe] = {recipe.tier: recipe for recipe in RECIPES}
# the hidden recipe: forging a spoon while holding one of each of these, and the fee
SECRET_INPUTS = ("spoon", "foon", "knork", "superior")
SECRET_RECIPE = Recipe("spoon", "umbleh", 2_500_000, 1.0)

PAY_TAX = 0.02
PAY_RANGE = (250, 625_000)

YOINK_BASE = 0.35
YOINK_SLOPE = 0.10  # per doubling of the target's net worth over yours
YOINK_ODDS = (0.15, 0.60)
YOINK_TAKE = (0.10, 0.30)  # of their balance, when it works
YOINK_TAKE_CAP = 100_000
YOINK_MIN = 1_000  # both wallets need this much
YOINK_FINE = 0.10  # of your balance, paid to them when caught
YOINK_FINE_RANGE = (1_000, 25_000)
YOINK_COOLDOWN = datetime.timedelta(seconds=60)
YOINK_SHIELD = datetime.timedelta(minutes=10)  # after being yoinked, nobody can yoink you
DRAWER_TIME = datetime.timedelta(minutes=2)

SEARCH_COOLDOWN = datetime.timedelta(seconds=20)
SEARCH_CHOICES = 3
SEARCH_RANGE = (750, 3_000)
SEARCH_BUST = 0.08  # the odds a search costs Ð instead
SEARCH_BUST_RANGE = (250, 1_500)
# what a search can turn up on top of the Ð, and the odds of each
SEARCH_FINDS: tuple[tuple[str, float], ...] = (
    ("plastic", 0.08),
    ("bamboo", 0.03),
    ("foon", 0.02),
    ("knork", 0.02),
    ("spoon", 0.01),
)

HACK_COOLDOWN = datetime.timedelta(seconds=45)
HACK_ODDS = 0.55
HACK_RANGE = (2_500, 12_500)
HACK_MIN = 1_000
HACK_FINE_RANGE = (1_500, 6_000)

BEG_COOLDOWN = datetime.timedelta(seconds=15)
BEG_RANGE = (150, 1_250)
BEG_NOTHING = 0.2
BEG_SPORK = 0.04  # someone hands you a plastic spork instead

TICK = datetime.timedelta(minutes=10)
TICKS_SHOWN = 24
TICKS_KEPT = 6 * 24 * 7
VOLATILITY = 0.025  # standard deviation of one tick's log return
REVERSION = 0.03  # share of the distance back to the anchor closed each tick
PRICE_BAND = (0.5, 2.0)  # times the anchor
DOGE_WEIGHT = 0.05  # how much of real Dogecoin's 24h change leaks into a tick
DOGE_CLAMP = 10.0  # percent, before the weight
DOGE_TIMEOUT = 5.0
DOGE_CACHE_SECONDS = 1800
EVENT_CHANCE = 1 / 12
EVENT_PERCENT = (20, 40)
SELL_FEE = 0.05
TRADE_MAX = 25

PAYOUTS: dict[str, int] = {
    "straight": 35,
    "split": 17,
    "street": 11,
    "corner": 8,
    "six_line": 5,
    "dozen": 2,
    "column": 2,
    "red": 1,
    "black": 1,
    "odd": 1,
    "even": 1,
    "low": 1,
    "high": 1,
}
CHIPS: tuple[int, ...] = (250, 1_000, 2_500, 10_000, 25_000)
DEFAULT_CHIP = 2_500
MIN_BET = 250
MAX_BET = 125_000  # on one spot
MAX_ROUND = 625_000  # per player per round
BETTING_SECONDS = 45
TABLE_DEBOUNCE = 2.0  # seconds between public table edits
HISTORY_SIZE = 10
MAX_TABLES = 100
SPIN_SECONDS = 3.0
SPIN_HOLD_SECONDS = 0.8
ROUND_KEEP = datetime.timedelta(days=7)
