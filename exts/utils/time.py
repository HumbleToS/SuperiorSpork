import datetime
from datetime import timedelta

import discord

from .wording import plural


class ts:
    def __init__(self, value: datetime.datetime) -> None:
        self.value: datetime.datetime = value

    def __format__(self, __format_spec: str) -> str:
        spec, _, _ = __format_spec.partition("|")
        if not spec:
            return discord.utils.format_dt(self.value)
        return discord.utils.format_dt(self.value, style=spec)  # type: ignore


def how_old(time: timedelta) -> str:
    days, hours = time.days, time.seconds // 3600
    return f"{days:,} days and {plural(hours):hour} old"


def how_long(time: timedelta) -> str:
    # the three largest units that aren't leading zeros: `2d 4h 12m`, `43m 14s`, `0s`
    seconds = max(int(time.total_seconds()), 0)
    units = (("d", seconds // 86400), ("h", seconds // 3600 % 24), ("m", seconds // 60 % 60), ("s", seconds % 60))
    for index, (_, value) in enumerate(units):
        if value:
            return " ".join(f"{value}{unit}" for unit, value in units[index : index + 3])
    return "0s"
