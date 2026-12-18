from __future__ import annotations

import asyncio
import functools
import io
import itertools
import logging
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw, ImageFont

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

_logger = logging.getLogger(__name__)

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
FONTS = {"display": "Silkscreen-Bold.ttf", "big": "ChakraPetch-Bold.ttf", "text": "ShareTechMono-Regular.ttf"}
WIDTH, HEIGHT = 1200, 300
FRAME_MS = 50
HOLD_MS = 2000
REVEAL_FRAMES = 34
LOOP_FRAMES = 48
TAPE_STEP = 12  # pixels the market tape moves per frame
TAPE_FRAME_MS = 80
SS = 4  # shapes are drawn this many times larger and shrunk, since Pillow doesn't antialias them
RENDER_TIMEOUT = 8.0
RGB = tuple[int, int, int]
RGBA = tuple[int, int, int, int]

SCREEN_DEEP: RGB = (8, 20, 15)
SCREEN: RGB = (14, 33, 25)
SCREEN_LIGHT: RGB = (24, 52, 39)
GOLD: RGB = (194, 166, 51)
GOLD_LIGHT: RGB = (232, 207, 110)
GOLD_DARK: RGB = (128, 105, 28)
CREAM: RGB = (244, 236, 214)
CREAM_DIM: RGB = (150, 162, 146)
RED: RGB = (190, 36, 46)
BLACK: RGB = (22, 22, 26)
STEEL: RGB = (176, 184, 192)
STEEL_DARK: RGB = (96, 104, 114)
UP: RGB = (88, 196, 120)
DOWN: RGB = (226, 84, 84)
ORANGE: RGB = (236, 128, 40)
SMOKE: RGB = (120, 124, 120)
BAMBOO: RGB = (200, 164, 98)
BRONZE: RGB = (176, 112, 64)
BRAND: tuple[RGB, ...] = (
    SCREEN_DEEP, SCREEN, SCREEN_LIGHT, GOLD, GOLD_LIGHT, GOLD_DARK, CREAM, CREAM_DIM, RED,
    BLACK, STEEL, STEEL_DARK, UP, DOWN, ORANGE, SMOKE, BAMBOO, BRONZE,
)  # fmt: skip
CLEAR: RGBA = (0, 0, 0, 0)

ITEM_COLOURS: dict[str, tuple[RGB, RGB]] = {
    "plastic": (CREAM, STEEL),
    "bamboo": (BAMBOO, GOLD_DARK),
    "stainless": (STEEL, STEEL_DARK),
    "titanium": (STEEL_DARK, SMOKE),
    "gold": (GOLD, GOLD_LIGHT),
    "superior": (GOLD_LIGHT, GOLD),
    "umbleh": (RED, GOLD_LIGHT),
    "foon": (SMOKE, STEEL_DARK),
    "knork": (SMOKE, STEEL_DARK),
    "spoon": (SMOKE, STEEL_DARK),
}
TEXT_LEFT = 52
GRID = 24
BRACKET = 44
SCATTER: tuple[tuple[int, int, float], ...] = (
    (720, 70, 24), (1110, 230, -38), (470, 250, 160), (1040, 40, 200), (150, 380, -20), (880, 410, 70),
    (330, 30, 110), (620, 300, -70),
)  # fmt: skip
TITLE_BASE = 74
BIG_BASE = 184
SUB_BASE = 250
TEXT_WIDTH = 560
STAGE_X = 930
PC = (1040, 200)
SCREEN_BOX = (20, 18, 200, 124)
ICON_SIZE = 128
ICONS: tuple[str, ...] = (
    "doge", "mine", "daily", "market", "forge", "top", "yoink", "search", "hack", "beg", "lore",
    "spork_plastic", "spork_bamboo", "spork_stainless", "spork_titanium", "spork_gold", "spork_superior",
    "spork_umbleh", "spork_foon", "spork_knork", "spork_spoon",
)  # fmt: skip


@dataclass(frozen=True)
class Banner:
    data: bytes
    filename: str
    durations: tuple[int, ...] = ()  # one per frame, empty for a still image

    @property
    def length(self) -> int:
        return sum(self.durations)


def mix(a: RGB, b: RGB, amount: float) -> RGB:
    return (
        round(a[0] + (b[0] - a[0]) * amount),
        round(a[1] + (b[1] - a[1]) * amount),
        round(a[2] + (b[2] - a[2]) * amount),
    )


def solid(colour: RGB, alpha: int = 255) -> RGBA:
    return (*colour, alpha)


def clamp(t: float) -> float:
    return 0.0 if t < 0 else 1.0 if t > 1 else t


def span(t: float, start: float, end: float) -> float:
    return clamp((t - start) / (end - start))


def ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def ease_in(t: float) -> float:
    return t * t


def ease_in_out(t: float) -> float:
    return 4 * t**3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def ease_back(t: float) -> float:
    c = 1.70158
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


def ease_bounce(t: float) -> float:
    n, d = 7.5625, 2.75
    if t < 1 / d:
        return n * t * t
    if t < 2 / d:
        t -= 1.5 / d
        return n * t * t + 0.75
    if t < 2.5 / d:
        t -= 2.25 / d
        return n * t * t + 0.9375
    t -= 2.625 / d
    return n * t * t + 0.984375


def _palette_colours() -> list[RGB]:
    colours = dict.fromkeys(BRAND)
    for a, b in itertools.combinations(BRAND, 2):
        colours[mix(a, b, 0.5)] = None
    for base in (SCREEN, SCREEN_DEEP):
        for colour in BRAND:
            for amount in (0.25, 0.75):
                colours[mix(base, colour, amount)] = None
    return list(colours)[:256]


@functools.cache
def palette() -> Image.Image:
    colours = _palette_colours()
    flat = [channel for colour in colours for channel in colour]
    image = Image.new("P", (1, 1))
    image.putpalette(flat + flat[:3] * (256 - len(colours)))
    return image


def flatten(frame: Image.Image) -> Image.Image:
    return frame.quantize(palette=palette(), dither=Image.Dither.NONE)


def still(frame: Image.Image) -> Banner:
    buffer = io.BytesIO()
    flatten(frame).save(buffer, "PNG")
    return Banner(buffer.getvalue(), "banner.png")


def animate(frames: Sequence[Image.Image], durations: Sequence[int], *, loop: bool, name: str = "banner.gif") -> Banner:
    flat = [flatten(frame) for frame in frames]
    buffer = io.BytesIO()
    # without a loop count a gif plays once and rests on its last frame
    extra: dict[str, int] = {"loop": 0} if loop else {}
    flat[0].save(
        buffer, "GIF", save_all=True, append_images=flat[1:], duration=list(durations), disposal=1, optimize=False, **extra
    )
    return Banner(buffer.getvalue(), name, tuple(durations))


def reveal(draw: Callable[[float], Image.Image], frames: int = REVEAL_FRAMES) -> Banner:
    images = [draw(i / (frames - 1)) for i in range(frames)]
    return animate(images, [FRAME_MS] * (frames - 1) + [HOLD_MS], loop=False)


def ambient(draw: Callable[[float], Image.Image], frames: int = LOOP_FRAMES, frame_ms: int = FRAME_MS) -> Banner:
    # phase runs from 0 up to, never onto, 1, so the last frame leads straight back into the first
    return animate([draw(i / frames) for i in range(frames)], [frame_ms] * frames, loop=True)


@functools.cache
def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / FONTS[kind]), size)


def _glyph(kind: str, char: str) -> bytes:
    image = Image.new("L", (64, 64))
    ImageDraw.Draw(image).text((8, 8), char, font=font(kind, 32), fill=255)
    return image.tobytes()


@functools.cache
def _notdef(kind: str) -> bytes:
    return _glyph(kind, "￿")


@functools.lru_cache(maxsize=4096)
def has_glyph(kind: str, char: str) -> bool:
    if char == " ":
        return True
    drawn = _glyph(kind, char)
    return drawn != _notdef(kind) and any(drawn)


def safe_name(name: str, fallback: str, limit: int = 20) -> str:
    # the fallback wins when emoji or other scripts would leave the font too little to draw
    for candidate in (name, fallback):
        kept = " ".join("".join(char for char in candidate if has_glyph("text", char)).split())
        if sum(char.isalnum() for char in kept) >= 2:
            return kept if len(kept) <= limit else kept[: limit - 1].rstrip() + "…"
    return "someone"


def fit(text: str, kind: str, size: int, width: int) -> str:
    face = font(kind, size)
    if face.getlength(text) <= width:
        return text
    while text and face.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def fit_size(text: str, kind: str, size: int, width: int, smallest: int) -> int:
    while size > smallest and font(kind, size).getlength(text) > width:
        size -= 2
    return size


class Pen:
    def __init__(self, width: int, height: int, unit: float = 1.0) -> None:
        self.size = (width, height)
        self.unit = unit * SS
        self.image = Image.new("RGBA", (width * SS, height * SS), CLEAR)
        self.draw = ImageDraw.Draw(self.image)

    def _box(self, box: Sequence[float]) -> list[float]:
        return [value * self.unit for value in box]

    def ellipse(self, box: Sequence[float], fill: RGBA) -> None:
        self.draw.ellipse(self._box(box), fill=fill)

    def rect(self, box: Sequence[float], fill: RGBA, radius: float = 0) -> None:
        self.draw.rounded_rectangle(self._box(box), radius=radius * self.unit, fill=fill)

    def polygon(self, points: Sequence[tuple[float, float]], fill: RGBA) -> None:
        self.draw.polygon([(x * self.unit, y * self.unit) for x, y in points], fill=fill)

    def ring(self, box: Sequence[float], fill: RGBA, width: float) -> None:
        self.draw.ellipse(self._box(box), outline=fill, width=max(1, round(width * self.unit)))

    def done(self) -> Image.Image:
        return self.image.resize(self.size, Image.Resampling.LANCZOS)


def put(frame: Image.Image, sprite: Image.Image, centre: tuple[float, float]) -> None:
    frame.paste(sprite, (round(centre[0] - sprite.width / 2), round(centre[1] - sprite.height / 2)), sprite)


def scaled(sprite: Image.Image, scale: float) -> Image.Image:
    size = (max(1, round(sprite.width * scale)), max(1, round(sprite.height * scale)))
    return sprite.resize(size, Image.Resampling.BILINEAR)


@functools.lru_cache(maxsize=16)
def silhouette(kind: str, length: int, colour: RGB, angle: float) -> Image.Image:
    shape = utensil(kind, length).rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    sprite = Image.new("RGBA", shape.size, solid(colour))
    sprite.putalpha(shape.getchannel("A"))
    return sprite


@functools.cache
def panel(width: int = WIDTH, height: int = HEIGHT, background: RGB = SCREEN, border: RGB = GOLD) -> Image.Image:
    # a monitor: pixel grid, scanlines, hud corners and a few sporks lying around behind everything
    grid, scan = (mix(GOLD, GOLD_LIGHT, 0.5), GOLD_DARK) if background == GOLD else (SCREEN_LIGHT, SCREEN_DEEP)
    image = Image.new("RGB", (width, height), SCREEN_DEEP)
    draw = ImageDraw.Draw(image)
    edge = 8
    draw.rectangle((edge, edge, width - edge - 1, height - edge - 1), fill=background)
    for x, y, angle in SCATTER:
        if x < width and y < height:
            put(image, silhouette("plastic", 150, mix(background, grid, 0.5), angle), (x, y))
    for x in range(edge + GRID, width - edge, GRID):
        draw.line([(x, edge), (x, height - edge - 1)], fill=grid)
    for y in range(edge + GRID, height - edge, GRID):
        draw.line([(edge, y), (width - edge - 1, y)], fill=grid)
    for y in range(edge + 2, height - edge, 4):
        draw.line([(edge, y), (width - edge - 1, y)], fill=mix(background, scan, 0.5))
    draw.rectangle((edge, edge, width - edge - 1, height - edge - 1), outline=mix(border, background, 0.5), width=2)
    for x, y, sx, sy in ((edge, edge, 1, 1), (width - edge - 1, edge, -1, 1), (edge, height - edge - 1, 1, -1),
                         (width - edge - 1, height - edge - 1, -1, -1)):  # fmt: skip
        draw.rectangle(sorted_box(x, y, x + sx * BRACKET, y + sy * 5), fill=border)
        draw.rectangle(sorted_box(x, y, x + sx * 5, y + sy * BRACKET), fill=border)
    return image


def sorted_box(x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _frame(background: RGB, border: RGB) -> Image.Image:
    return panel(WIDTH, HEIGHT, background, border)


@functools.lru_cache(maxsize=256)
def text_sprite(text: str, kind: str, size: int, colour: RGB) -> tuple[Image.Image, tuple[int, int, int, int]]:
    # the box is measured from the left end of the baseline
    face = font(kind, size)
    left, top, right, bottom = (int(value) for value in face.getbbox(text, anchor="ls"))
    mask = Image.new("L", (max(1, right - left), max(1, bottom - top)))
    ImageDraw.Draw(mask).text((-left, -top), text, font=face, fill=255, anchor="ls")
    sprite = Image.new("RGBA", mask.size, solid(colour))
    sprite.putalpha(mask)
    return sprite, (left, top, right, bottom)


def write(
    frame: Image.Image, at: tuple[float, float], text: str, kind: str, size: int, colour: RGB, scale: float = 1
) -> None:
    # anchored at the left of the baseline, and grown from the left edge when scaled
    # an ease that lands a hair above zero would otherwise leave a one-pixel speck
    if scale < 0.05 or not text:
        return
    sprite, (left, top, _, bottom) = text_sprite(text, kind, size, colour)
    if scale != 1:
        sprite = scaled(sprite, scale)
    middle = at[1] + (top + bottom) / 2
    frame.paste(sprite, (round(at[0] + left), round(middle - sprite.height / 2)), sprite)


def write_centred(frame: Image.Image, centre: tuple[float, float], text: str, kind: str, size: int, colour: RGB) -> None:
    sprite, _ = text_sprite(text, kind, size, colour)
    put(frame, sprite, centre)


@functools.lru_cache(maxsize=64)
def plate(
    title: str,
    sub: str = "",
    *,
    background: RGB = SCREEN,
    border: RGB = GOLD,
    title_colour: RGB = GOLD,
    sub_colour: RGB = CREAM_DIM,
) -> Image.Image:
    image = _frame(background, border).copy()
    write(image, (TEXT_LEFT, TITLE_BASE), title, "display", 30, title_colour)
    if sub:
        write(image, (TEXT_LEFT, SUB_BASE), fit(sub, "text", 30, TEXT_WIDTH), "text", 30, sub_colour)
    return image


def big(frame: Image.Image, text: str, colour: RGB = CREAM, scale: float = 1, base: int = BIG_BASE) -> None:
    write(frame, (TEXT_LEFT - 4, base), text, "big", fit_size(text, "big", 92, TEXT_WIDTH, 40), colour, scale)


def _utensil(pen: Pen, kind: str) -> None:
    body, inner = (solid(colour) for colour in ITEM_COLOURS[kind])
    if kind == "knork":
        pen.ellipse((0, 33, 14, 51), body)
        pen.polygon([(7, 33), (176, 34), (176, 50), (7, 51)], body)
        pen.polygon([(160, 28), (270, 24), (298, 42), (270, 60), (160, 56)], body)
        pen.polygon([(170, 52), (268, 54), (290, 44), (268, 50)], inner)
        for y in (36, 48):
            pen.rect((262, y - 3, 304, y + 3), CLEAR, radius=3)
        return
    start = 30 if kind == "foon" else 0
    pen.ellipse((start, 33, start + 14, 51), body)
    pen.polygon([(start + 7, 33), (196, 35), (196, 49), (start + 7, 51)], body)
    pen.ellipse((190, 6, 296, 78), body)
    pen.ellipse((202, 16, 282, 68), inner)
    if kind == "foon":
        pen.rect((4, 28, 40, 56), body, radius=5)
        for y in (37, 47):
            pen.rect((-4, y - 3, 22, y + 3), CLEAR, radius=3)
    if kind in ("superior", "umbleh"):
        pen.polygon([(214, 6), (300, 6), (300, 26), (240, 12)], CLEAR)
        pen.rect((196, 7, 292, 11), solid(CREAM), radius=2)
    if kind == "umbleh":
        for x in (40, 80, 120, 160):
            pen.rect((x, 33, x + 12, 51), solid(GOLD_LIGHT), radius=3)
    if kind not in ("foon", "spoon"):
        for y in (30, 54):
            pen.rect((262, y - 3.5, 304, y + 3.5), CLEAR, radius=3.5)


@functools.lru_cache(maxsize=64)
def utensil(kind: str, length: int = 300) -> Image.Image:
    # side on, handle at the left, 84 tall for every 300 long
    unit = length / 300
    pen = Pen(length, round(84 * unit), unit)
    _utensil(pen, kind)
    return pen.done()


def swing(frame: Image.Image, sprite: Image.Image, pivot: tuple[float, float], angle: float) -> None:
    # turns the sprite about its left end, which stays on the pivot
    turned = sprite.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    radians = math.radians(angle)
    half = sprite.width / 2
    put(frame, turned, (pivot[0] + half * math.cos(radians), pivot[1] - half * math.sin(radians)))


@functools.cache
def coin(size: int = 56) -> Image.Image:
    pen = Pen(size, size)
    pen.ellipse((0, 0, size, size), solid(GOLD_DARK))
    pen.ellipse((3, 3, size - 3, size - 3), solid(GOLD))
    pen.ring((9, 9, size - 9, size - 9), solid(GOLD_LIGHT), 2)
    image = pen.done()
    write_centred(image, (size / 2, size / 2 + 1), "Ð", "display", round(size * 0.46), GOLD_DARK)
    return image


def flipped(sprite: Image.Image, turn: float) -> Image.Image:
    width = max(4, round(sprite.width * abs(math.cos(turn))))
    return sprite.resize((width, sprite.height), Image.Resampling.BILINEAR)


@functools.cache
def glove(closed: bool) -> Image.Image:
    pen = Pen(120, 150)
    pen.rect((20, 0, 100, 24), solid(CREAM), radius=6)
    pen.rect((20, 20, 100, 26), solid(STEEL), radius=2)
    pen.rect((16, 24, 104, 102), solid(CREAM), radius=28)
    reach = 112 if closed else 146
    for index, x in enumerate((18, 40, 62, 84)):
        pen.rect((x, 70, x + 20, reach - (6 if index in (0, 3) else 0)), solid(CREAM), radius=10)
    for x in (39, 61, 83):
        pen.rect((x - 1, 78, x + 1, reach - 18), solid(STEEL), radius=1)
    thumb = (88, 40, 116, 96) if not closed else (80, 52, 106, 96)
    pen.ellipse(thumb, solid(CREAM))
    return pen.done()


@functools.cache
def computer() -> Image.Image:
    # a beige box monitor on a stand; the screen sits at SCREEN_BOX
    case = mix(CREAM, STEEL, 0.5)
    pen = Pen(220, 180)
    pen.rect((0, 0, 220, 146), solid(case), radius=14)
    pen.rect((12, 10, 208, 132), solid(STEEL_DARK), radius=8)
    pen.rect(SCREEN_BOX, solid(SCREEN_DEEP), radius=4)
    pen.ellipse((190, 134, 200, 144), solid(UP))
    pen.rect((92, 146, 128, 164), solid(STEEL_DARK))
    pen.rect((52, 160, 168, 178), solid(case), radius=6)
    image = pen.done()
    draw = ImageDraw.Draw(image)
    for index, width in enumerate((70, 112, 52)):
        y = 30 + index * 14
        draw.rectangle((30, y, 30 + width, y + 5), fill=mix(SCREEN_DEEP, UP, 0.75))
    write_centred(image, (110, 96), "Ð", "display", 40, GOLD)
    return image


@functools.cache
def crucible() -> Image.Image:
    pen = Pen(220, 90)
    pen.polygon([(0, 10), (220, 10), (190, 90), (30, 90)], solid(STEEL_DARK))
    pen.rect((0, 4, 220, 18), solid(GOLD_DARK), radius=6)
    pen.ellipse((14, 0, 206, 18), solid(ORANGE))
    return pen.done()


@functools.cache
def crown() -> Image.Image:
    pen = Pen(60, 34)
    pen.polygon([(0, 34), (4, 4), (18, 20), (30, 0), (42, 20), (56, 4), (60, 34)], solid(GOLD))
    return pen.done()


@functools.cache
def stack() -> Image.Image:
    image = Image.new("RGBA", (96, 100), CLEAR)
    disc = coin(96).resize((96, 36), Image.Resampling.BILINEAR)
    for index in range(4):
        image.paste(disc, (0, 64 - index * 16), disc)
    return image


@functools.cache
def candles() -> Image.Image:
    pen = Pen(112, 112)
    for index, (top, bottom, colour) in enumerate(((56, 100, UP), (44, 78, DOWN), (28, 82, UP), (8, 60, UP))):
        x = 6 + index * 27
        pen.rect((x + 7, max(0, top - 8), x + 11, min(112, bottom + 8)), solid(colour), radius=2)
        pen.rect((x, top, x + 18, bottom), solid(colour), radius=3)
    return pen.done()


@functools.cache
def magnifier() -> Image.Image:
    pen = Pen(150, 150)
    pen.polygon([(78, 90), (90, 78), (148, 136), (136, 148)], solid(GOLD_DARK))
    pen.ellipse((0, 0, 104, 104), solid(STEEL))
    pen.ellipse((10, 10, 94, 94), solid(mix(SCREEN_LIGHT, CREAM, 0.35)))
    pen.ellipse((24, 20, 44, 40), solid(CREAM))
    return pen.done()


@functools.lru_cache(maxsize=4)
def terminal(width: int, height: int) -> Image.Image:
    pen = Pen(width, height)
    pen.rect((0, 0, width, height), solid(STEEL_DARK), radius=12)
    pen.rect((6, 28, width - 6, height - 6), solid(BLACK), radius=8)
    for index, colour in enumerate((DOWN, GOLD, UP)):
        pen.ellipse((14 + index * 20, 8, 26 + index * 20, 20), solid(colour))
    return pen.done()


@functools.cache
def book() -> Image.Image:
    pen = Pen(150, 110)
    pen.rect((0, 10, 150, 110), solid(GOLD_DARK), radius=8)
    pen.polygon([(8, 4), (73, 14), (73, 100), (8, 92)], solid(CREAM))
    pen.polygon([(142, 4), (77, 14), (77, 100), (142, 92)], solid(CREAM))
    for y in (30, 44, 58, 72):
        pen.rect((18, y, 62, y + 4), solid(STEEL), radius=2)
        pen.rect((88, y, 132, y + 4), solid(STEEL), radius=2)
    return pen.done()


@functools.cache
def flame() -> Image.Image:
    pen = Pen(60, 90)
    pen.ellipse((6, 36, 54, 88), solid(ORANGE))
    pen.polygon([(8, 62), (30, 0), (52, 62)], solid(ORANGE))
    pen.ellipse((18, 56, 42, 86), solid(GOLD_LIGHT))
    pen.polygon([(19, 72), (30, 34), (41, 72)], solid(GOLD_LIGHT))
    return pen.done()


@functools.cache
def glow(size: int = 360, colour: RGB = ORANGE) -> Image.Image:
    image = Image.new("RGBA", (size, size), solid(colour, 0))
    mask = Image.radial_gradient("L").resize((size, size)).point([max(0, 230 - value * 230 // 160) for value in range(256)])
    image.putalpha(mask)
    return image


def sparks(frame: Image.Image, origin: tuple[float, float], t: float, count: int = 9, reach: float = 70) -> None:
    if not 0 < t < 1:
        return
    draw = ImageDraw.Draw(frame)
    for index in range(count):
        angle = math.pi + math.pi * (index + 0.5) / count
        inner = reach * ease_out(t) * 0.45
        outer = reach * ease_out(t) * (0.8 + 0.2 * (index % 3) / 2)
        if outer - inner < 2:
            continue
        x, y = math.cos(angle), math.sin(angle)
        colour = GOLD_LIGHT if index % 2 else CREAM
        draw.line(
            [(origin[0] + x * inner, origin[1] + y * inner), (origin[0] + x * outer, origin[1] + y * outer)],
            fill=colour,
            width=4 if t < 0.5 else 3,
        )


def odometer(frame: Image.Image, at: tuple[int, int], before: int, after: int, t: float) -> int:
    # returns the x where the counter ends
    digits = max(2, len(str(max(before, after))))
    value = before + (after - before) * ease_in_out(t)
    width, height, gap = 40, 54, 6
    for position in range(digits):
        place = 10 ** (digits - 1 - position)
        current = math.floor(value / place) % 10
        roll = value - math.floor(value) if place == 1 else max(0.0, (value % place) - (place - 1))
        cell = Image.new("RGB", (width, height), SCREEN_DEEP)
        for offset, digit in ((0, current), (1, (current + 1) % 10)):
            write_centred(cell, (width / 2, height / 2 + (offset - roll) * height), str(digit), "display", 34, CREAM)
        x = at[0] + position * (width + gap)
        frame.paste(cell, (x, at[1]))
        ImageDraw.Draw(frame).rectangle((x - 1, at[1] - 1, x + width, at[1] + height), outline=GOLD_DARK, width=2)
    return at[0] + digits * (width + gap)


def daily(amount: int, streak: int, before: int) -> Banner:
    base = plate("Daily")
    label_end = TEXT_LEFT + round(font("text", 28).getlength("Streak")) + 18
    write(base, (TEXT_LEFT, SUB_BASE), "Streak", "text", 28, CREAM_DIM)
    landing = [(1030 + dx, 196 - 14 * index) for index, dx in enumerate((-18, 14, -4, 20, -12))]

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        big(frame, f"+Ð{amount:,}", GOLD_LIGHT, ease_back(span(t, 0.0, 0.25)))
        end = odometer(frame, (label_end, 208), before, streak, span(t, 0.45, 0.85))
        if streak >= 7:
            flicker = 1 + 0.08 * math.sin(t * math.tau * 4)
            sprite = flame().resize((60, round(90 * flicker)), Image.Resampling.BILINEAR)
            frame.paste(sprite, (end + 10, 262 - sprite.height), sprite)
        spork = utensil("gold", 380).rotate(6, resample=Image.Resampling.BICUBIC, expand=True)
        put(frame, spork, (905, 222))
        for index, (x, y) in enumerate(landing):
            local = span(t, 0.05 + index * 0.09, 0.40 + index * 0.09)
            if local <= 0:
                continue
            top = -40.0
            put(frame, flipped(coin(), local * 3 * math.pi), (x, top + (y - top) * ease_bounce(local)))
        return frame

    return reveal(draw)


def mine(amount: int, kind: str | None, snapped: bool, jackpot: bool) -> Banner:
    sub = "Bare hands" if kind is None else utensil_name(kind)
    base = plate("Mine", sub)
    x = TEXT_LEFT + round(font("text", 30).getlength(sub)) + 14
    for word, colour, shown in (("jackpot", ORANGE, jackpot), ("snapped", DOWN, snapped)):
        if shown:
            write(base, (x, SUB_BASE), word, "text", 30, colour)
            x += round(font("text", 30).getlength(word)) + 14
    pc = computer()
    put(base, pc, PC)
    left, top = PC[0] - pc.width // 2, PC[1] - pc.height // 2
    screen = (left + SCREEN_BOX[0], top + SCREEN_BOX[1], left + SCREEN_BOX[2], top + SCREEN_BOX[3])
    burst = 7 if jackpot else 3
    pivot = (770.0, 108.0)
    strike, raised = -14.0, 42.0
    impact = (1032.0, 176.0)

    def angle_at(t: float) -> float:
        if t < 0.22:
            return raised + (strike - raised) * ease_in(span(t, 0.0, 0.22))
        if t < 0.38:
            return strike + (raised * 0.6 - strike) * ease_out(span(t, 0.22, 0.38))
        if t < 0.52:
            return raised * 0.6 + (strike - raised * 0.6) * ease_in(span(t, 0.38, 0.52))
        return strike

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        screen_fx(frame, screen, t, jackpot)
        for index in range(burst):
            local = span(t, 0.54 + index * 0.03, 0.92 + index * 0.01)
            if 0 < local < 1:
                reach = (index - (burst - 1) / 2) * 46
                y = PC[1] - 40 - 150 * local + 210 * local * local
                put(frame, flipped(coin(40), local * 3 * math.pi), (PC[0] + reach * local, y))
        if kind is None:
            hits = (span(t, 0.0, 0.22), span(t, 0.38, 0.52))
            lift = 1 - (
                ease_in(hits[1]) if t >= 0.38 else ease_in(hits[0]) if t < 0.22 else 1 - ease_out(span(t, 0.22, 0.38))
            )
            y = 150 - 96 * lift
            sleeve(frame, 1040, y - 70)
            put(frame, glove(closed=True), (1040, y))
        elif snapped and t >= 0.52:
            fall = span(t, 0.52, 0.9)
            sprite = utensil(kind, 300)
            swing(frame, sprite.crop((0, 0, 186, sprite.height)), pivot, strike)
            head = sprite.crop((186, 0, sprite.width, sprite.height))
            spin = head.rotate(strike - 160 * ease_out(fall), resample=Image.Resampling.BICUBIC, expand=True)
            put(frame, spin, (1010 + 60 * fall, 160 + 100 * ease_bounce(fall)))
        else:
            swing(frame, utensil(kind, 300), pivot, angle_at(t))
        sparks(frame, impact, span(t, 0.22, 0.36))
        sparks(frame, impact, span(t, 0.52, 0.68), reach=90)
        big(frame, f"+Ð{amount:,}", GOLD_LIGHT, ease_back(span(t, 0.52, 0.72)))
        return frame

    return reveal(draw)


def screen_fx(frame: Image.Image, screen: tuple[int, int, int, int], t: float, jackpot: bool) -> None:
    # each hit flashes the screen, and the second one leaves it glitching
    draw = ImageDraw.Draw(frame)
    for start in (0.22, 0.52):
        if start <= t < start + 0.08:
            draw.rectangle(screen, fill=GOLD_LIGHT if jackpot else CREAM)
            return
    if t < 0.6:
        return
    height = screen[3] - screen[1]
    for index in range(5):
        y = screen[1] + (index * 37 + round(t * 400)) % height
        shift = 12 if (index + int(t * 20)) % 2 else -12
        bar = (max(screen[0], screen[0] + shift), y, min(screen[2], screen[2] + shift), min(screen[3], y + 6))
        draw.rectangle(bar, fill=GOLD if jackpot else mix(SCREEN_DEEP, UP, 0.75))


def sleeve(frame: Image.Image, x: float, bottom: float) -> None:
    if bottom > 14:
        ImageDraw.Draw(frame).rectangle((x - 32, 14, x + 32, bottom), fill=BLACK)


def utensil_name(kind: str) -> str:
    from .economy import item_name  # the economy imports nothing from here, so this never loops

    return item_name(kind)


def forge(burned: tuple[str, ...], made: str, success: bool, sub: str) -> Banner:
    base = plate("Forge", sub)
    pot = crucible()
    standing: list[tuple[Image.Image, Image.Image]] = []
    for kind in burned:
        upright = utensil(kind, 150).rotate(90, resample=Image.Resampling.BICUBIC, expand=True)
        hot = Image.new("RGBA", upright.size, solid(ORANGE))
        hot.putalpha(upright.getchannel("A"))
        standing.append((upright, hot))
    gap = 52 if len(burned) <= 3 else 40
    spots = [STAGE_X + (index - (len(burned) - 1) / 2) * gap for index in range(len(burned))]
    result = utensil(made, 260)
    result_colour = GOLD_LIGHT if success else DOWN

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        pulse = 0.75 + 0.15 * math.sin(t * math.tau * 3) + 0.5 * math.exp(-(((t - 0.55) / 0.06) ** 2))
        put(frame, scaled(glow(), pulse), (STAGE_X, 190))
        melt = span(t, 0.12, 0.52)
        if melt < 1:
            for x, (upright, hot) in zip(spots, standing, strict=True):
                height = max(1, round(upright.height * (1 - ease_in(melt))))
                tinted = Image.blend(upright, hot, min(1.0, melt * 1.6)).resize((upright.width, height))
                frame.paste(tinted, (round(x - upright.width / 2), 200 - height), tinted)
        rise = span(t, 0.55, 0.8)
        if rise > 0:
            y = 230 - 110 * ease_back(rise)
            put(frame, result, (STAGE_X, y))
            if success:
                shimmer(frame, result, (STAGE_X, y), span(t, 0.78, 1.0))
            else:
                smoke(frame, (STAGE_X, 130), span(t, 0.52, 0.9))
        put(frame, pot, (STAGE_X, 236))
        big(frame, utensil_name(made).upper(), result_colour, ease_back(span(t, 0.6, 0.8)))
        return frame

    return reveal(draw)


def rays_at(
    draw: ImageDraw.ImageDraw, centre: tuple[float, float], angles: Sequence[float], width: float, reach: float, colour: RGB
) -> None:
    for angle in angles:
        points = [centre]
        points += [
            (centre[0] + math.cos(angle + side) * reach, centre[1] + math.sin(angle + side) * reach)
            for side in (-width, width)
        ]
        draw.polygon(points, fill=solid(colour))


def shimmer(frame: Image.Image, sprite: Image.Image, centre: tuple[float, float], t: float) -> None:
    if not 0 < t < 1:
        return
    band = Image.new("L", sprite.size)
    x = -60 + (sprite.width + 120) * ease_in_out(t)
    ImageDraw.Draw(band).polygon([(x, 0), (x + 40, 0), (x + 10, sprite.height), (x - 30, sprite.height)], fill=200)
    mask = Image.composite(band, Image.new("L", sprite.size), sprite.getchannel("A"))
    light = Image.new("RGBA", sprite.size, solid(CREAM))
    light.putalpha(mask)
    put(frame, light, centre)


def smoke(frame: Image.Image, centre: tuple[float, float], t: float) -> None:
    if not 0 < t < 1:
        return
    draw = ImageDraw.Draw(frame)
    colour = mix(SMOKE, SCREEN, ease_in(t))
    for index in range(7):
        angle = index / 7 * math.tau
        radius = 26 + 40 * ease_out(t)
        x = centre[0] + math.cos(angle) * 70 * ease_out(t)
        y = centre[1] + math.sin(angle) * 34 * ease_out(t)
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour)


@dataclass(frozen=True)
class Legend:
    title: str
    sub: str
    background: RGB
    ink: RGB  # title, name and the medallion's ring
    sub_colour: RGB
    rays: RGB


LEGENDS: dict[str, Legend] = {
    "superior": Legend(
        "Superior Spork forged", "Knife, spoon and fork in one", GOLD, SCREEN_DEEP, GOLD_DARK, mix(GOLD, GOLD_LIGHT, 0.5)
    ),
    "umbleh": Legend("umbleh's Spork claimed", "Superpowers on", SCREEN, RED, CREAM_DIM, mix(SCREEN, RED, 0.25)),
}  # fmt: skip


def legend(kind: str, name: str) -> Banner:
    look = LEGENDS[kind]
    base = plate(look.title, background=look.background, border=look.ink, title_colour=look.ink)
    big(base, fit(name, "big", 64, TEXT_WIDTH).upper(), CREAM if look.background == SCREEN else look.ink, base=176)
    write(base, (TEXT_LEFT, SUB_BASE), look.sub, "text", 30, look.sub_colour)
    medallion = Pen(250, 250)
    medallion.ellipse((0, 0, 250, 250), solid(GOLD_DARK if look.background == GOLD else look.ink))
    medallion.ellipse((8, 8, 242, 242), solid(SCREEN_DEEP))
    disc = medallion.done()
    put(disc, utensil(kind, 200).rotate(20, resample=Image.Resampling.BICUBIC, expand=True), (125, 125))
    rays = 12
    ray_colour = look.rays
    stage = (620, 14, WIDTH - 14, HEIGHT - 14)
    centre = (STAGE_X - stage[0], 150 - stage[1])

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        layer = Image.new("RGBA", (stage[2] - stage[0], stage[3] - stage[1]), CLEAR)
        turn = t * math.tau / rays
        rays_at(
            ImageDraw.Draw(layer), centre, [turn + index * math.tau / rays for index in range(rays)], 0.11, 700, ray_colour
        )
        frame.paste(layer, stage[:2], layer)
        put(frame, disc, (STAGE_X, 150))
        return frame

    return ambient(draw, 36)


def market(quotes: tuple[tuple[str, int, float], ...], breaking: str | None) -> Banner:
    base = plate("Spork Exchange")
    tape_y, tape_height = 104 if breaking else 130, 84
    entries: list[Image.Image] = []
    for name, price, change in quotes:
        colour = UP if change > 0 else DOWN if change < 0 else CREAM_DIM
        label, _ = text_sprite(name.upper(), "display", 26, CREAM)
        value, _ = text_sprite(f"Ð{price:,}", "text", 30, CREAM)
        move, _ = text_sprite(f"{abs(change):.1f}%", "text", 26, colour)
        width = label.width + value.width + move.width + 26 + 62
        entry = Image.new("RGBA", (width, tape_height), CLEAR)
        x = 0
        for sprite in (label, value):
            entry.paste(sprite, (x, (tape_height - sprite.height) // 2), sprite)
            x += sprite.width + 14
        arrow = ImageDraw.Draw(entry)
        middle = tape_height // 2
        if change >= 0:
            arrow.polygon([(x, middle + 8), (x + 18, middle + 8), (x + 9, middle - 8)], fill=solid(colour))
        else:
            arrow.polygon([(x, middle - 8), (x + 18, middle - 8), (x + 9, middle + 8)], fill=solid(colour))
        entry.paste(move, (x + 24, (tape_height - move.height) // 2), move)
        arrow.ellipse((width - 30, middle - 4, width - 22, middle + 4), fill=solid(GOLD_DARK))
        entries.append(entry)
    period = sum(entry.width for entry in entries)
    inner = WIDTH - 28
    tape = Image.new("RGB", (period * (inner // period + 2), tape_height), SCREEN_DEEP)
    x = 0
    while x < tape.width:
        for entry in entries:
            tape.paste(entry, (x, 0), entry)
            x += entry.width
    if breaking:
        ImageDraw.Draw(base).rectangle((14, 206, WIDTH - 14, 262), fill=SCREEN_LIGHT)
        write(base, (200, 244), fit(breaking, "text", 28, WIDTH - 240), "text", 28, CREAM)
    frames = max(LOOP_FRAMES, round(period / TAPE_STEP))
    # an even count of half-second blinks, so the loop never cuts one short
    blinks = 2 * max(1, round(frames * TAPE_FRAME_MS / 1000))

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        offset = round(t * period)
        frame.paste(tape.crop((offset, 0, offset + inner, tape_height)), (14, tape_y))
        if breaking:
            on = int(t * blinks) % 2 == 0
            ImageDraw.Draw(frame).rectangle((14, 206, 186, 262), fill=RED if on else CREAM)
            write_centred(frame, (100, 235), "BREAKING", "display", 24, CREAM if on else RED)
        return frame

    return ambient(draw, frames, TAPE_FRAME_MS)


def yoink(amount: int, caught: bool) -> Banner:
    base = plate("Yoink", "Caught, into the Drawer" if caught else "Clean getaway")
    ground = 238
    loot = stack()

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        down = ease_out(span(t, 0.0, 0.3))
        up = ease_in(span(t, 0.42, 0.75)) if not caught else 0.25 * ease_out(span(t, 0.42, 0.55))
        hand_y = -40 + (ground - 70 + 40) * down - 300 * up
        grabbed = t >= 0.34
        if not grabbed or caught:
            put(frame, loot, (STAGE_X, ground))
        if grabbed and not caught:
            put(frame, loot, (STAGE_X, hand_y + 70))
        sleeve(frame, STAGE_X, hand_y - 70)
        put(frame, glove(closed=grabbed), (STAGE_X, hand_y))
        if caught:
            slam = ease_bounce(span(t, 0.55, 0.85))
            cage(frame, round(-250 + 274 * slam))
        sign = "-" if caught else "+"
        big(frame, f"{sign}Ð{amount:,}", DOWN if caught else UP, ease_back(span(t, 0.6, 0.8)))
        return frame

    return reveal(draw)


def cage(frame: Image.Image, top: int) -> None:
    draw = ImageDraw.Draw(frame)
    left, right, bottom = STAGE_X - 150, STAGE_X + 150, top + 250
    draw.rectangle((left, top, right, top + 14), fill=STEEL_DARK)
    draw.rectangle((left, bottom - 14, right, bottom), fill=STEEL_DARK)
    for x in range(left + 10, right, 34):
        draw.rectangle((x, top, x + 8, bottom), fill=STEEL)


def top(names: tuple[str, ...]) -> Banner:
    base = plate("Leaderboard")
    blocks = ((600, 130, STEEL), (790, 90, GOLD), (980, 160, BRONZE))
    order = (1, 0, 2)
    draw_base = ImageDraw.Draw(base)
    for place, (x, y, colour) in zip(order, blocks, strict=True):
        if place >= len(names):
            continue
        draw_base.rectangle((x, y + 40, x + 180, 286), fill=colour)
        write_centred(base, (x + 90, y + 84), str(place + 1), "display", 44, SCREEN_DEEP)
        if place:
            write_centred(base, (x + 90, y + 14), fit(names[place], "text", 26, 200), "text", 26, CREAM)
    first = fit(names[0], "text", 32, 260) if names else ""
    first_sprite, _ = text_sprite(first, "text", 32, GOLD_LIGHT)
    first_centre = (blocks[1][0] + 90, blocks[1][1] + 12)
    put(base, crown(), (first_centre[0], first_centre[1] - 42))

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        if first:
            put(frame, first_sprite, first_centre)
            shimmer(frame, first_sprite, first_centre, span(t, 0.0, 0.6))
        return frame

    return ambient(draw)


def wallet(rank: str, balance: int, worth: int, progress: float, kind: str | None) -> Banner:
    frame = plate("Wallet", f"Net worth Ð{worth:,}").copy()
    big(frame, f"Ð{balance:,}", CREAM, base=168)
    draw = ImageDraw.Draw(frame)
    write(frame, (640, 94), fit(rank.upper(), "display", 30, 520), "display", 30, GOLD_LIGHT)
    draw.rounded_rectangle((640, 116, 1150, 132), radius=8, fill=SCREEN_DEEP)
    if progress > 0:
        draw.rounded_rectangle((640, 116, 640 + max(16, round(510 * clamp(progress))), 132), radius=8, fill=GOLD)
    if kind is None:
        put(frame, glove(closed=False).rotate(90, expand=True), (900, 214))
    else:
        put(frame, utensil(kind, 340), (900, 214))
    return still(frame)


def pay(amount: int, tax: int) -> Banner:
    frame = plate("Pay", f"Ð{tax:,} utensil tax").copy()
    big(frame, f"Ð{amount - tax:,}", CREAM)
    draw = ImageDraw.Draw(frame)
    for index, x in enumerate((800, 850, 900)):
        put(frame, coin(72), (x - 40, 150 - index * 6))
    draw.rectangle((930, 142, 1040, 158), fill=GOLD)
    draw.polygon([(1040, 120), (1090, 150), (1040, 180)], fill=GOLD)
    return still(frame)


def search(amount: int, busted: bool, found: str | None, spot: str) -> Banner:
    base = plate("Search", spot)
    lens = magnifier()
    item = utensil(found, 220) if found else None
    ground = 236

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        if t < 0.5:
            sweep = span(t, 0.0, 0.5)
            put(frame, lens, (700 + 400 * ease_in_out(sweep), 150 - 50 * math.sin(sweep * math.tau)))
            return frame
        for index in range(3):
            local = span(t, 0.5 + index * 0.05, 0.9 + index * 0.03)
            if 0 < local < 1:
                reach = (index - 1) * 80
                y = 130 + 200 * ease_in(local) if busted else ground - 230 * local + 200 * local * local
                put(frame, flipped(coin(44), local * 3 * math.pi), (STAGE_X + reach * local, y))
        if item is not None:
            rise = ease_back(span(t, 0.5, 0.75))
            put(frame, item, (STAGE_X, ground - 100 * rise))
            shimmer(frame, item, (STAGE_X, ground - 100 * rise), span(t, 0.75, 1.0))
        if busted:
            smoke(frame, (STAGE_X, 180), span(t, 0.5, 0.9))
        put(frame, lens, (STAGE_X + 90, 120))
        sign, colour = ("-", DOWN) if busted else ("+", GOLD_LIGHT)
        big(frame, f"{sign}Ð{amount:,}", colour, ease_back(span(t, 0.55, 0.75)))
        return frame

    return reveal(draw)


HACK_LINES = ("$ ping target", "$ brute --spork", "$ pull --doge")


def hack(amount: int, success: bool, target: str) -> Banner:
    base = plate("Hack", target)
    window = terminal(500, 236)
    left, top = 660, 34
    base.paste(window, (left, top), window)
    stamp, colour = ("ACCESS GRANTED", UP) if success else ("TRACED", DOWN)

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        typed = span(t, 0.0, 0.45) * sum(len(line) for line in HACK_LINES)
        for index, line in enumerate(HACK_LINES):
            shown = line[: max(0, round(typed))]
            typed -= len(line)
            write(frame, (left + 24, top + 66 + index * 34), shown, "text", 24, UP)
        progress = span(t, 0.45, 0.7)
        if progress > 0:
            ImageDraw.Draw(frame).rectangle((left + 24, top + 170, left + 24 + round(452 * progress), top + 186), fill=UP)
        if t >= 0.7 and (success or int(t * 12) % 2 == 0):
            write_centred(frame, (left + 250, top + 208), stamp, "display", 26, colour)
        sign, big_colour = ("+", GOLD_LIGHT) if success else ("-", DOWN)
        big(frame, f"{sign}Ð{amount:,}", big_colour, ease_back(span(t, 0.72, 0.9)))
        return frame

    return reveal(draw)


def beg(amount: int, found: str | None, giver: str) -> Banner:
    base = plate("Beg", f"Asked {giver}")
    hand_open = glove(closed=False).rotate(180)
    hand_closed = glove(closed=True).rotate(180)
    drops = [utensil(found, 160).rotate(80, resample=Image.Resampling.BICUBIC, expand=True)] if found else []
    if not found and amount:
        drops = [coin(56)] * (1 + (amount >= 500) + (amount >= 1_000))
    palm = 190

    def draw(t: float) -> Image.Image:
        frame = base.copy()
        falls = [span(t, 0.1 + index * 0.12, 0.45 + index * 0.12) for index in range(len(drops))]
        caught = bool(falls) and falls[-1] >= 1
        y = palm + (0 if drops else 30 * ease_out(span(t, 0.5, 0.8)))
        ImageDraw.Draw(frame).rectangle((STAGE_X - 32, y + 60, STAGE_X + 32, HEIGHT - 14), fill=BLACK)
        put(frame, hand_closed if caught else hand_open, (STAGE_X, y))
        for index, (sprite, fall) in enumerate(zip(drops, falls, strict=True)):
            # coins vanish into the closed hand; a spork stays in it
            if 0 < fall < 1 or (found and fall >= 1):
                put(frame, sprite, (STAGE_X + (index - 1) * 14, -60 + (y - 50 + 60) * ease_bounce(fall)))
        if found:
            text, colour = utensil_name(found).upper(), GOLD_LIGHT
        elif amount:
            text, colour = f"+Ð{amount:,}", GOLD_LIGHT
        else:
            text, colour = "NOTHING", CREAM_DIM
        big(frame, text, colour, ease_back(span(t, 0.55, 0.75)))
        return frame

    return reveal(draw)


def lore(key: str, title: str, sub: str, locked: bool) -> Banner:
    frame = plate("Spork Codex", sub).copy()
    big(frame, title.upper(), CREAM_DIM if locked else CREAM)
    centre = (STAGE_X, 150)
    if key in ITEM_COLOURS:
        if locked:
            put(frame, silhouette(key, 340, SCREEN_LIGHT, 10), centre)
            write_centred(frame, centre, "?", "big", 120, CREAM_DIM)
        else:
            put(frame, glow(300, RED if key == "umbleh" else GOLD), centre)
            put(frame, utensil(key, 340).rotate(10, resample=Image.Resampling.BICUBIC, expand=True), centre)
    elif key == "drawer":
        put(frame, utensil("foon", 220).rotate(30, resample=Image.Resampling.BICUBIC, expand=True), (STAGE_X, 160))
        cage(frame, 26)
    elif key == "doge":
        put(frame, glow(300, GOLD), centre)
        put(frame, coin(170), centre)
    elif key == "treasury":
        put(frame, scaled(stack(), 2.0), centre)
    elif key == "exchange":
        put(frame, scaled(candles(), 1.8), centre)
    elif key == "monsieur":
        put(frame, utensil("stainless", 260).rotate(90, resample=Image.Resampling.BICUBIC, expand=True), centre)
        tie = ImageDraw.Draw(frame)
        knot = (STAGE_X, 112)
        tie.polygon([knot, (knot[0] - 34, knot[1] - 18), (knot[0] - 34, knot[1] + 18)], fill=RED)
        tie.polygon([knot, (knot[0] + 34, knot[1] - 18), (knot[0] + 34, knot[1] + 18)], fill=RED)
        tie.ellipse((knot[0] - 9, knot[1] - 9, knot[0] + 9, knot[1] + 9), fill=RED)
    return still(frame)


def prompt() -> Image.Image:
    image = terminal(124, 100).copy()
    write_centred(image, (62, 64), ">_", "display", 36, UP)
    return image


def icon(name: str) -> bytes:
    # a square png for the bot's own emoji of this name
    if name.startswith("spork_"):
        sprite = utensil(name.removeprefix("spork_"), 140).rotate(45, resample=Image.Resampling.BICUBIC, expand=True)
    else:
        sprites: dict[str, Callable[[], Image.Image]] = {
            "doge": lambda: coin(112),
            "mine": lambda: scaled(computer(), 0.62),
            "daily": lambda: scaled(flame(), 1.3),
            "market": candles,
            "forge": lambda: scaled(crucible(), 0.55),
            "top": lambda: scaled(crown(), 2),
            "yoink": lambda: scaled(glove(closed=False), 0.8),
            "search": lambda: scaled(magnifier(), 0.8),
            "hack": prompt,
            "beg": lambda: scaled(glove(closed=False).rotate(180), 0.8),
            "lore": book,
        }
        sprite = sprites[name]()
    image = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), CLEAR)
    put(image, sprite, (ICON_SIZE / 2, ICON_SIZE / 2))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def warm() -> None:
    palette()
    for kind in ITEM_COLOURS:
        utensil(kind)
    coin()
    glove(closed=True)
    glove(closed=False)
    computer()
    crucible()
    stack()
    flame()
    glow()
    magnifier()
    terminal(500, 236)


_cache: dict[tuple[object, ...], Banner] = {}
_cache_lock = threading.Lock()
_render_lock = threading.Lock()
CACHE_SIZE = 64


def cached(render: Callable[..., Banner], *args: object) -> Banner:
    key = (render.__name__, *args)
    with _cache_lock:
        hit = _cache.get(key)
    if hit is not None:
        return hit
    with _render_lock:
        banner = render(*args)
    with _cache_lock:
        if len(_cache) >= CACHE_SIZE:
            _cache.pop(next(iter(_cache)))
        _cache[key] = banner
    return banner


def made(render: Callable[..., Banner], *args: object) -> Banner:
    with _render_lock:
        return render(*args)


async def build(render: Callable[..., Banner], *args: object, fresh: bool = False) -> Banner | None:
    # a failed or slow render is logged and gives None, so the reply still goes out without it
    try:
        job = made if fresh else cached
        return await asyncio.wait_for(asyncio.to_thread(job, render, *args), timeout=RENDER_TIMEOUT)
    except TimeoutError:
        _logger.warning(f"Banner {render.__name__} took longer than {RENDER_TIMEOUT}s")
    except Exception:
        _logger.exception(f"Banner {render.__name__} failed")
    return None
