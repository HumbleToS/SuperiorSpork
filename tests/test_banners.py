"""Real renders of every banner, the felt and the emoji art, held to the sizes Discord takes and the time a reply can wait."""

import io
import time

import pytest
from PIL import Image

from exts.utils import banners, felt
from exts.utils.banners import Banner
from exts.utils.roulette import pick_bet

LIMIT = 3 * 1024 * 1024
SECONDS = 4.0

CASES = {
    "daily": (banners.daily, (4_687, 8, 7)),
    "mine": (banners.mine, (562, "stainless", False, False)),
    "mine_jackpot": (banners.mine, (2_810, "gold", False, True)),
    "mine_snapped": (banners.mine, (223, "plastic", True, False)),
    "mine_hands": (banners.mine, (25, None, False, False)),
    "forge": (banners.forge, (("plastic",) * 3, "bamboo", True, "3 Plastic Sporks")),
    "forge_fail": (banners.forge, (("titanium",) * 3, "knork", False, "3 Titanium Sporks")),
    "forge_secret": (banners.forge, (("spoon", "foon", "knork", "superior"), "umbleh", True, "Secret recipe")),
    "superior": (banners.legend, ("superior", "Somebody")),
    "umbleh": (banners.legend, ("umbleh", "Somebody")),
    "market": (banners.market, ((("Plastic", 1_550, 3.2), ("Superior", 1_010_000, -1.1)), "Camping season starts early")),
    "yoink": (banners.yoink, (23_456, False)),
    "yoink_caught": (banners.yoink, (2_500, True)),
    "top": (banners.top, (("one", "two", "three"),)),
    "wallet": (banners.wallet, ("Bamboo Bro", 12_345, 40_000, 0.4, "umbleh")),
    "pay": (banners.pay, (10_000, 200)),
    "search": (banners.search, (2_345, False, None, "Couch cushions")),
    "search_find": (banners.search, (1_200, False, "bamboo", "Server room")),
    "search_bust": (banners.search, (800, True, None, "Dishwasher")),
    "hack": (banners.hack, (9_876, True, "the Fork Bank")),
    "hack_fail": (banners.hack, (3_000, False, "a smart fridge")),
    "beg": (banners.beg, (640, None, "a retired ladle")),
    "beg_no": (banners.beg, (0, None, "Monsieur Spork")),
    "beg_spork": (banners.beg, (0, "plastic", "umbleh")),
    "lore": (banners.lore, ("superior", "Superior Spork", "Mines x8 · Never breaks", False)),
    "lore_locked": (banners.lore, ("umbleh", "???", "Locked", True)),
    "lore_drawer": (banners.lore, ("drawer", "The Drawer", "Where it all happens", False)),
    "lore_monsieur": (banners.lore, ("monsieur", "Monsieur Spork", "The croupier", False)),
    "table": (felt.table, ((("red", tuple(range(1, 37, 2)), 2_500, 2), ("straight", (17,), 1_250_000, 1)), (17, 0, 3))),
    "spin": (felt.spin, (17, 0.3)),
}


@pytest.fixture(scope="module", autouse=True)
def warm() -> None:
    banners.warm()
    felt.warm()


@pytest.mark.parametrize("name", sorted(CASES))
def test_banner_fits_and_renders_fast(name: str) -> None:
    render, args = CASES[name]
    started = time.perf_counter()
    banner = render(*args)
    assert time.perf_counter() - started < SECONDS
    assert isinstance(banner, Banner) and 0 < len(banner.data) < LIMIT
    image = Image.open(io.BytesIO(banner.data))
    assert image.size == (banners.WIDTH, banners.HEIGHT) or name in ("table", "spin")
    if banner.durations:
        # pillow folds repeated frames into one longer frame, so the play time is what has to match
        played = 0
        for index in range(image.n_frames):
            image.seek(index)
            played += image.info["duration"]
        assert played == banner.length


def test_felt_table_shows_bets_placed_through_pick_bet() -> None:
    bet = pick_bet("7-12", 2_500)
    banner = felt.table(((bet.kind, bet.numbers, bet.amount, 1),), ())
    assert banner.filename == "table.png"


@pytest.mark.parametrize("amount", [250, 2_500, 12_500, 137_000, 1_250_000])
def test_chip_labels_stay_short(amount: int) -> None:
    assert len(felt.chip_label(amount)) <= 4


@pytest.mark.parametrize("name", banners.ICONS)
def test_emoji_art(name: str) -> None:
    image = Image.open(io.BytesIO(banners.icon(name)))
    assert image.size == (banners.ICON_SIZE, banners.ICON_SIZE) and image.mode == "RGBA"
    assert image.getchannel("A").getbbox() is not None


def test_names_fall_back_when_the_font_cannot_draw_them() -> None:
    assert banners.safe_name("🥄🥄", "spoonfan") == "spoonfan"
    assert banners.safe_name("🥄", "🥄") == "someone"
