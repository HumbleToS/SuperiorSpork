from enum import Enum


class Status(Enum):
    online = "<:desktop_online:1227088846655586384>"
    idle = "<:idle:1227088830188884009>"
    dnd = "<:do_not_disturb:1227088811012657295>"
    offline = "<:offline:1227088791244771359>"


# the bot's own application emojis by name, filled once they're fetched or made at load
EMOTES: dict[str, str] = {}


def emote(name: str) -> str | None:
    return EMOTES.get(name)


def lead(name: str, text: str) -> str:
    found = EMOTES.get(name)
    return f"{found} {text}" if found else text
