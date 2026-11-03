import math
from typing import SupportsAbs


class plural:
    def __init__(self, value: SupportsAbs[int]) -> None:
        self.value = value

    def __format__(self, format_spec: str) -> str:
        v = self.value
        singular, _, plural = format_spec.partition("|")
        plural = plural or f"{singular}s"
        if abs(v) != 1:
            return f"{v:,} {plural}"
        return f"{v:,} {singular}"


def meter(value: float, limit: float, width: int = 5) -> str:
    # a short text bar of how much of `limit` the value fills; anything above zero lights at least one block
    filled = min(width, math.ceil(width * value / limit)) if value > 0 and limit > 0 else 0
    return "▰" * filled + "▱" * (width - filled)
