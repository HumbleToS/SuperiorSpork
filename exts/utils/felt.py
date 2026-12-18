from __future__ import annotations

import dataclasses
import functools
import math
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw

from .banners import (
    BLACK,
    BRONZE,
    CREAM,
    CREAM_DIM,
    GOLD,
    GOLD_DARK,
    GOLD_LIGHT,
    RED,
    SCREEN_DEEP,
    SCREEN_LIGHT,
    STEEL,
    STEEL_DARK,
    Banner,
    Pen,
    animate,
    ease_back,
    ease_bounce,
    ease_out,
    mix,
    panel,
    put,
    scaled,
    solid,
    span,
    still,
    text_sprite,
    utensil,
    write,
    write_centred,
)
from .roulette import OUTSIDE, WHEEL, colour
from .tuning import SPIN_HOLD_SECONDS, SPIN_SECONDS

if TYPE_CHECKING:
    from .banners import RGB

    Box = tuple[int, int, int, int]
    Spot = tuple[str, tuple[int, ...], int, int]  # kind, numbers, total staked, players on it

WIDTH, HEIGHT = 1200, 460
ZERO_W, CELL_W, CELL_H, COLUMN_W = 76, 74, 72, 84
LEFT = (WIDTH - ZERO_W - 12 * CELL_W - COLUMN_W) // 2
GRID_LEFT = LEFT + ZERO_W
GRID_RIGHT = GRID_LEFT + 12 * CELL_W
GRID_TOP = 100
GRID_BOTTOM = GRID_TOP + 3 * CELL_H
DOZEN_BOTTOM = GRID_BOTTOM + 58
EVEN_BOTTOM = DOZEN_BOTTOM + 58
INSET = 3
HISTORY_Y = 56
CHIP = 46
POCKET_COLOURS: dict[str, RGB] = {"zero": GOLD, "red": RED, "black": BLACK}
WHEEL_SIZE = 400
WHEEL_CENTRE = (600, 230)
TRACK_RADIUS = 181
POCKET_RADIUS = 112
SPIN_FRAMES = 46
LAND_AT = 0.74
OUTSIDE_KEYS: dict[tuple[str, tuple[int, ...]], str] = {
    (kind, tuple(sorted(numbers))): key for key, (kind, _, numbers) in OUTSIDE.items()
}


def cell_box(number: int) -> Box:
    if number == 0:
        return LEFT, GRID_TOP, GRID_LEFT, GRID_BOTTOM
    column, row = (number - 1) // 3, 2 - (number - 1) % 3
    x, y = GRID_LEFT + column * CELL_W, GRID_TOP + row * CELL_H
    return x, y, x + CELL_W, y + CELL_H


def _outside_boxes() -> dict[str, Box]:
    boxes: dict[str, Box] = {}
    for index in range(3):
        top = GRID_TOP + (2 - index) * CELL_H
        boxes[f"column{index + 1}"] = (GRID_RIGHT, top, GRID_RIGHT + COLUMN_W, top + CELL_H)
        left = GRID_LEFT + index * 4 * CELL_W
        boxes[f"dozen{index + 1}"] = (left, GRID_BOTTOM, left + 4 * CELL_W, DOZEN_BOTTOM)
    for index, key in enumerate(("low", "even", "red", "black", "odd", "high")):
        left = GRID_LEFT + index * 2 * CELL_W
        boxes[key] = (left, DOZEN_BOTTOM, left + 2 * CELL_W, EVEN_BOTTOM)
    return boxes


BOXES = _outside_boxes()


def centre(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def inset(box: Box, by: int = INSET) -> Box:
    return box[0] + by, box[1] + by, box[2] - by, box[3] - by


def spot_centre(kind: str, numbers: tuple[int, ...]) -> tuple[float, float]:
    key = OUTSIDE_KEYS.get((kind, numbers))
    if key is not None:
        return centre(BOXES[key])
    if numbers == (0,):
        return centre(cell_box(0))
    if 0 in numbers:
        if kind == "corner":
            return GRID_LEFT, GRID_BOTTOM
        rows = [centre(cell_box(number))[1] for number in numbers if number]
        return GRID_LEFT, sum(rows) / len(rows)
    points = [centre(cell_box(number)) for number in numbers]
    x = sum(point[0] for point in points) / len(points)
    y = sum(point[1] for point in points) / len(points)
    # chips on a street or six line sit on the bottom edge of the row they cover
    return x, GRID_BOTTOM if kind in ("street", "six_line") else y


def winning_boxes(result: int) -> list[Box]:
    boxes = [cell_box(result)]
    boxes += [BOXES[key] for key, (_, _, numbers) in OUTSIDE.items() if result in numbers]
    return boxes


@functools.cache
def diamond(fill: RGB) -> Image.Image:
    pen = Pen(84, 46)
    pen.polygon([(0, 23), (42, 0), (84, 23), (42, 46)], solid(CREAM))
    pen.polygon([(6, 23), (42, 3.5), (78, 23), (42, 42.5)], solid(fill))
    return pen.done()


@functools.cache
def base() -> Image.Image:
    pen = Pen(WIDTH, HEIGHT)
    pen.rect(
        (LEFT - INSET, GRID_TOP - INSET, GRID_RIGHT + COLUMN_W + INSET, GRID_BOTTOM + INSET), solid(GOLD_DARK), radius=4
    )
    pen.rect((GRID_LEFT - INSET, GRID_BOTTOM - INSET, GRID_RIGHT + INSET, EVEN_BOTTOM + INSET), solid(GOLD_DARK), radius=4)
    pen.rect(inset(cell_box(0)), solid(GOLD), radius=3)
    for number in range(1, 37):
        pen.rect(inset(cell_box(number)), solid(POCKET_COLOURS[colour(number)]), radius=3)
    for box in BOXES.values():
        pen.rect(inset(box), solid(SCREEN_LIGHT), radius=3)
    image = panel(WIDTH, HEIGHT).copy()
    layout = pen.done()
    image.paste(layout, (0, 0), layout)
    for number in range(37):
        write_centred(image, centre(cell_box(number)), str(number), "big", 34, SCREEN_DEEP if number == 0 else CREAM)
    for key, box in BOXES.items():
        if key in ("red", "black"):
            put(image, diamond(POCKET_COLOURS[key]), centre(box))
            continue
        label = "2:1" if key.startswith("column") else OUTSIDE[key][1]
        write_centred(image, centre(box), label.upper(), "display", 24, CREAM)
    return image


def chip_label(amount: int) -> str:
    if amount < 1000:
        return str(amount)
    if amount >= 1_000_000:
        return f"{math.floor(amount / 100_000) / 10:g}M"
    if amount >= 10_000:
        return f"{amount // 1000}K"
    return f"{math.floor(amount / 100) / 10:g}K"


def chip_colours(amount: int) -> tuple[RGB, RGB, RGB]:
    # body, rim marks, ink: a colour per chip size, like a real rack
    if amount < 1_000:
        return CREAM, RED, SCREEN_DEEP
    if amount < 2_500:
        return RED, CREAM, CREAM
    if amount < 10_000:
        return BRONZE, CREAM, CREAM
    if amount < 25_000:
        return BLACK, GOLD, CREAM
    return GOLD, CREAM, SCREEN_DEEP


@functools.lru_cache(maxsize=128)
def chip(amount: int, stacked: bool) -> Image.Image:
    body, marks, ink = chip_colours(amount)
    lift = 6 if stacked else 0
    pen = Pen(CHIP, CHIP + lift)
    if stacked:
        pen.ellipse((0, lift, CHIP, CHIP + lift), solid(mix(body, SCREEN_DEEP, 0.5)))
    pen.ellipse((0, 0, CHIP, CHIP), solid(mix(body, SCREEN_DEEP, 0.25)))
    pen.ellipse((1.5, 1.5, CHIP - 1.5, CHIP - 1.5), solid(body))
    half = CHIP / 2
    for index in range(8):
        angle = index * math.tau / 8
        points = [
            (half + radius * math.sin(angle + side), half - radius * math.cos(angle + side))
            for radius, side in ((half - 1.5, -0.2), (half - 1.5, 0.2), (half - 7, 0.24), (half - 7, -0.24))
        ]
        pen.polygon(points, solid(marks))
    pen.ring((8, 8, CHIP - 8, CHIP - 8), solid(marks), 1.5)
    image = pen.done()
    label = chip_label(amount)
    write_centred(image, (half, half), label, "big", 17 if len(label) <= 3 else 14, ink)
    return image


@functools.lru_cache(maxsize=64)
def disc(number: int, size: int) -> Image.Image:
    pen = Pen(size, size)
    pen.ellipse((0, 0, size, size), solid(GOLD_LIGHT))
    pen.ellipse((3, 3, size - 3, size - 3), solid(POCKET_COLOURS[colour(number)]))
    image = pen.done()
    write_centred(image, (size / 2, size / 2), str(number), "big", round(size * 0.5), SCREEN_DEEP if number == 0 else CREAM)
    return image


def history_strip(frame: Image.Image, history: tuple[int, ...]) -> None:
    x = LEFT + 22
    for index, number in enumerate(history):
        size = 46 if index == 0 else 38
        put(frame, disc(number, size), (x, HISTORY_Y))
        x += size / 2 + 26 if index == 0 else 46
    if not history:
        write(frame, (LEFT, HISTORY_Y + 10), "FIRST SPIN", "display", 24, CREAM_DIM)


def table(spots: tuple[Spot, ...], history: tuple[int, ...], result: int | None = None) -> Banner:
    frame = base().copy()
    history_strip(frame, history)
    if result is not None:
        lit = [inset(box) for box in winning_boxes(result)]
        shade = Image.new("RGBA", frame.size, solid(SCREEN_DEEP, 170))
        dimmed = Image.alpha_composite(frame.convert("RGBA"), shade).convert("RGB")
        dimmed.paste(frame.crop((0, 0, WIDTH, GRID_TOP - 10)), (0, 0))
        for box in lit:
            dimmed.paste(frame.crop(box), box[:2])
        frame = dimmed
        draw = ImageDraw.Draw(frame)
        for box in lit:
            draw.rectangle(box, outline=GOLD_LIGHT, width=4)
        spots = tuple(spot for spot in spots if result in spot[1])
    for kind, numbers, total, players in spots:
        put(frame, chip(total, players > 1), spot_centre(kind, numbers))
    if result is not None:
        # the dolly: real tables mark the winner with a little statue, this one gets a spork
        x, y = centre(cell_box(result))
        dolly = utensil("gold", 96).rotate(55, resample=Image.Resampling.BICUBIC, expand=True)
        put(frame, dolly, (x + 14, y - 6))
    return dataclasses.replace(still(frame), filename="table.png")


def polar(origin: tuple[float, float], radius: float, degrees: float) -> tuple[float, float]:
    angle = math.radians(degrees)
    return origin[0] + radius * math.sin(angle), origin[1] - radius * math.cos(angle)


@functools.cache
def wheel() -> Image.Image:
    size = WHEEL_SIZE
    half = size / 2
    step = 360 / len(WHEEL)
    pen = Pen(size, size)

    def ring(radius: float, fill: RGB) -> None:
        pen.ellipse((half - radius, half - radius, half + radius, half + radius), solid(fill))

    ring(half, GOLD_DARK)
    ring(half - 4, STEEL_DARK)
    ring(half - 20, SCREEN_DEEP)
    ring(half - 42, GOLD)
    outer, inner = half - 44, half - 100
    for index, number in enumerate(WHEEL):
        start, end = (index - 0.5) * step + 0.7, (index + 0.5) * step - 0.7
        arc = [start + (end - start) * part / 4 for part in range(5)]
        points = [polar((half, half), outer, degrees) for degrees in arc]
        points += [polar((half, half), inner, degrees) for degrees in reversed(arc)]
        pen.polygon(points, solid(POCKET_COLOURS[colour(number)]))
    ring(inner - 2, GOLD_DARK)
    ring(inner - 6, SCREEN_LIGHT)
    ring(58, GOLD_DARK)
    image = pen.done()
    draw = ImageDraw.Draw(image)
    for index in range(len(WHEEL)):
        # led dots around the rim, every other one lit
        x, y = polar((half, half), half - 12, (index + 0.5) * step)
        lit = GOLD_LIGHT if index % 2 else STEEL
        draw.ellipse((x - 2.5, y - 2.5, x + 2.5, y + 2.5), fill=lit)
    for angle in (45, 135):
        put(image, utensil("gold", 150).rotate(angle, resample=Image.Resampling.BICUBIC, expand=True), (half, half))
    for index, number in enumerate(WHEEL):
        sprite, _ = text_sprite(str(number), "display", 17, SCREEN_DEEP if number == 0 else CREAM)
        turned = sprite.rotate(-index * step, resample=Image.Resampling.BICUBIC, expand=True)
        put(image, turned, polar((half, half), outer - 15, index * step))
    return image


@functools.cache
def ball() -> Image.Image:
    pen = Pen(18, 18)
    pen.ellipse((0, 0, 18, 18), solid(STEEL_DARK))
    pen.ellipse((1, 1, 16, 16), solid(STEEL))
    pen.ellipse((2, 2, 13, 13), solid(CREAM))
    return pen.done()


@functools.cache
def spin_stage() -> Image.Image:
    image = panel(WIDTH, HEIGHT).copy()
    write(image, (56, 84), "SPORK ROYALE", "display", 30, GOLD)
    write(image, (56, 400), "No more bets", "text", 30, CREAM_DIM)
    return image


def spin(result: int, start: float) -> Banner:
    pocket = WHEEL.index(result) * 360 / len(WHEEL)

    def wheel_at(t: float) -> float:
        return start * 360 + 540 * ease_out(t)

    landed = wheel_at(LAND_AT) + pocket

    def ball_at(t: float) -> tuple[float, float]:
        if t >= LAND_AT:
            return wheel_at(t) + pocket, POCKET_RADIUS
        # the ball runs against the wheel, slows, then drops off the track and bounces into its pocket
        degrees = landed + 1080 * (1 - ease_out(t / LAND_AT))
        drop = ease_bounce(span(t, 0.45, LAND_AT))
        return degrees, TRACK_RADIUS - (TRACK_RADIUS - POCKET_RADIUS) * drop

    word = {"zero": "THE Ð POCKET", "red": "RED", "black": "BLACK"}[colour(result)]
    frames: list[Image.Image] = []
    for index in range(SPIN_FRAMES):
        t = index / (SPIN_FRAMES - 1)
        frame = spin_stage().copy()
        put(frame, wheel().rotate(-wheel_at(t), resample=Image.Resampling.BICUBIC), WHEEL_CENTRE)
        degrees, radius = ball_at(t)
        put(frame, ball(), polar(WHEEL_CENTRE, radius, degrees))
        grow = ease_back(span(t, 0.82, 1.0))
        if grow > 0:
            put(frame, scaled(disc(result, 64), grow), WHEEL_CENTRE)
            number, _ = text_sprite(str(result), "big", 130, CREAM)
            put(frame, scaled(number, grow), (980, 210))
            label, _ = text_sprite(word, "display", 30, GOLD_LIGHT)
            put(frame, scaled(label, grow), (980, 300))
        frames.append(frame)
    # gifs keep frame times in hundredths of a second, so anything finer gets cut and the clip runs short
    step = round(SPIN_SECONDS * 100 / (SPIN_FRAMES - 1)) * 10
    durations = [step] * (SPIN_FRAMES - 1) + [round(SPIN_HOLD_SECONDS * 1000)]
    return animate(frames, durations, loop=False, name="spin.gif")


def warm() -> None:
    base()
    wheel()
    ball()
    spin_stage()
