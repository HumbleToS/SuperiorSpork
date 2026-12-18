from __future__ import annotations

import asyncio
import datetime
import io
import logging
import math
import random
from collections import Counter
from typing import TYPE_CHECKING, Any, Literal

import aiohttp
import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from .utils import banners
from .utils.cache import TTLCache
from .utils.economy import (
    BegResult,
    DailyResult,
    EconomyError,
    EconomyStore,
    ForgeResult,
    HackResult,
    MineResult,
    PayResult,
    SearchResult,
    Spork,
    Tick,
    TradeResult,
    Wallet,
    YoinkResult,
    change_percent,
    count_of,
    doge,
    next_rank,
    next_tick,
    rank_title,
    search_spots,
    sell_value,
    sparkline,
)
from .utils.emojis import EMOTES, emote, lead
from .utils.flavor import (
    BEG_GIVERS,
    HACK_TARGETS,
    LORE,
    LORE_LOCKED,
    LORE_SECRET,
    SEARCH_SPOTS,
    Flavor,
    Lore,
    refusal,
    refusal_text,
)
from .utils.layouts import SporkLayout
from .utils.time import ts
from .utils.tuning import (
    COMMAND_COOLDOWN,
    CURSED_BY_KEY,
    DOGE_CACHE_SECONDS,
    DOGE_TIMEOUT,
    FORGE_INPUTS,
    PRESS_COOLDOWN,
    RANKS,
    RECIPE_BY_TIER,
    RECIPES,
    SECRET_RECIPE,
    TICK,
    TICKS_KEPT,
    TICKS_SHOWN,
    TIER_BY_KEY,
    TIERS,
    TOP_SIZE,
)
from .utils.wording import meter, plural

if TYPE_CHECKING:
    import re
    from collections.abc import Awaitable, Callable

    from bot import Spork as SporkBot

    from .utils.context import GuildContext

    Target = GuildContext | discord.Interaction
    Reply = tuple[SporkLayout, list[discord.File]]

_logger = logging.getLogger(__name__)

DOGE_URL = "https://api.coingecko.com/api/v3/simple/price?ids=dogecoin&vs_currencies=usd&include_24hr_change=true"
DRAWER_METERS = 4
GOLD = discord.Colour(0xC2A633)
FORGE_CHOICES = [app_commands.Choice(name=TIER_BY_KEY[recipe.tier].name, value=recipe.tier) for recipe in RECIPES]
QUIET = discord.AllowedMentions.none()
LABELS = {
    "wallet": "Wallet",
    "mine": "Mine",
    "daily": "Daily",
    "market": "Market",
    "forge": "Forge",
    "top": "Leaderboard",
    "search": "Search",
    "hack": "Hack",
    "beg": "Beg",
    "lore": "Lore",
    "buy": "Buy",
    "sell": "Sell",
    "sellall": "Sell spares",
}
PAGES = ("wallet", "mine", "daily", "search", "hack", "beg", "market", "forge", "top", "lore")
ICONS = {
    "wallet": "doge",
    "mine": "mine",
    "daily": "daily",
    "search": "search",
    "hack": "hack",
    "beg": "beg",
    "market": "market",
    "forge": "forge",
    "top": "top",
    "lore": "lore",
}
LORE_ICONS = {"drawer": "lore", "doge": "doge", "treasury": "doge", "exchange": "market", "monsieur": "spork_stainless"}
LORE_CHOICES = [
    app_commands.Choice(name=LORE_LOCKED.title if key == LORE_SECRET else entry.title, value=key)
    for key, entry in LORE.items()
]
STYLES = {
    "primary": discord.ButtonStyle.primary,
    "green": discord.ButtonStyle.success,
    "grey": discord.ButtonStyle.secondary,
}


def economy(interaction: discord.Interaction) -> Economy | None:
    cog = interaction.client.get_cog("Economy") if isinstance(interaction.client, commands.Bot) else None
    return cog if isinstance(cog, Economy) else None


async def owns(interaction: discord.Interaction, owner: int) -> bool:
    if interaction.user.id == owner:
        return True
    await interaction.response.send_message(f"Only <@{owner}> can use these.", ephemeral=True)
    return False


class EconomyButton(
    ui.DynamicItem[ui.Button[Any]], template=r"spork:econ:(?P<owner>\d+):(?P<action>[a-z]+)(?::(?P<arg>[a-z]+))?"
):
    def __init__(
        self,
        owner: int,
        action: str,
        arg: str = "",
        *,
        label: str | None = None,
        style: discord.ButtonStyle | None = None,
        emoji: str | discord.PartialEmoji | None = None,
    ) -> None:
        super().__init__(
            ui.Button(
                label=label or LABELS.get(action, action.title()),
                style=style or discord.ButtonStyle.secondary,
                emoji=emoji,
                custom_id=f"spork:econ:{owner}:{action}" + (f":{arg}" if arg else ""),
            )
        )
        self.owner = owner
        self.action = action
        self.arg = arg

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item[Any], match: re.Match[str], /
    ) -> EconomyButton:
        owner, action, arg = int(match["owner"]), match["action"], match["arg"] or ""
        if isinstance(item, ui.Button):
            return cls(owner, action, arg, label=item.label, style=item.style, emoji=item.emoji)
        return cls(owner, action, arg)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await owns(interaction, self.owner)

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = economy(interaction)
        if cog is not None:
            await cog.press(interaction, self.action, self.arg)


class EquipSelect(ui.DynamicItem[ui.Select[Any]], template=r"spork:equip:(?P<owner>\d+)"):
    def __init__(self, owner: int, options: list[discord.SelectOption]) -> None:
        super().__init__(ui.Select(placeholder="Equip a spork", options=options, custom_id=f"spork:equip:{owner}"))
        self.owner = owner

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item[Any], match: re.Match[str], /
    ) -> EquipSelect:
        return cls(int(match["owner"]), item.options if isinstance(item, ui.Select) else [])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await owns(interaction, self.owner)

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = economy(interaction)
        if cog is not None and self.item.values:
            await cog.equip(interaction, int(self.item.values[0]))


class GoSelect(ui.DynamicItem[ui.Select[Any]], template=r"spork:go:(?P<owner>\d+)"):
    def __init__(self, owner: int, here: str = "") -> None:
        options = [
            discord.SelectOption(label=LABELS[page], value=page, emoji=emote(ICONS[page])) for page in PAGES if page != here
        ]
        super().__init__(ui.Select(placeholder="Go to…", options=options, custom_id=f"spork:go:{owner}"))
        self.owner = owner

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Item[Any], match: re.Match[str], /) -> GoSelect:
        return cls(int(match["owner"]))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await owns(interaction, self.owner)

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = economy(interaction)
        picked = self.item.values[0] if self.item.values else ""
        if cog is not None and picked in PAGES:
            await cog.press(interaction, picked, "")


class LoreSelect(ui.DynamicItem[ui.Select[Any]], template=r"spork:lore:(?P<owner>\d+)"):
    def __init__(self, owner: int, here: str = "", unlocked: bool = False) -> None:
        options: list[discord.SelectOption] = []
        for key, entry in LORE.items():
            hidden = key == LORE_SECRET and not unlocked
            options.append(
                discord.SelectOption(
                    label=LORE_LOCKED.title if hidden else entry.title,
                    value=key,
                    emoji=None if hidden else emote(lore_icon(key)),
                    default=key == here,
                )
            )
        super().__init__(ui.Select(placeholder="Read about…", options=options, custom_id=f"spork:lore:{owner}"))
        self.owner = owner

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item[Any], match: re.Match[str], /
    ) -> LoreSelect:
        return cls(int(match["owner"]))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await owns(interaction, self.owner)

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = economy(interaction)
        picked = self.item.values[0] if self.item.values else ""
        if cog is not None and picked in LORE:
            await cog.press(interaction, "lore", picked)


MATCHES: tuple[Callable[[str, str], bool], ...] = (
    lambda name, wanted: name == wanted,
    lambda name, wanted: name.startswith(wanted),
    lambda name, wanted: wanted in name,
)


def find_member(guild: discord.Guild, text: str) -> discord.Member | None:
    wanted = text.strip().removeprefix("@").casefold()
    if not wanted:
        return None
    people = [member for member in guild.members if not member.bot]
    for matches in MATCHES:
        found = [
            member
            for member in people
            if any(matches(name.casefold(), wanted) for name in (member.name, member.display_name, member.global_name or ""))
        ]
        if found:
            return min(found, key=lambda member: len(member.display_name))
    return None


class Someone(app_commands.Transformer):
    # the slash side keeps discord's user picker; the prefix side also takes part of a name, like "spk bal 2oox"
    @property
    def type(self) -> discord.AppCommandOptionType:
        return discord.AppCommandOptionType.user

    async def transform(self, interaction: discord.Interaction, value: Any, /) -> discord.Member:
        if not isinstance(value, discord.Member):
            raise app_commands.TransformerError(value, self.type, self)
        return value

    async def convert(self, ctx: commands.Context[Any], argument: str) -> discord.Member:
        found = find_member(ctx.guild, argument) if ctx.guild is not None else None
        return found or await commands.MemberConverter().convert(ctx, argument)


def button(
    owner: int,
    action: str,
    arg: str = "",
    *,
    label: str | None = None,
    style: Literal["primary", "green", "grey"] = "grey",
    icon: str | None = None,
) -> EconomyButton:
    found = emote(icon or ICONS.get(action, ""))
    return EconomyButton(owner, action, arg, label=label, style=STYLES[style], emoji=found)


def row(*items: ui.Item[Any]) -> ui.ActionRow[Any]:
    return ui.ActionRow[Any](*items)


def nav(owner: int, here: str = "") -> ui.ActionRow[Any]:
    return row(GoSelect(owner, here))


def gallery(banner: banners.Banner | None) -> tuple[list[ui.Item[Any]], list[discord.File]]:
    if banner is None:
        return [], []
    item = ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{banner.filename}"))
    return [item], [discord.File(io.BytesIO(banner.data), filename=banner.filename)]


def card(banner: banners.Banner | None, *items: ui.Item[Any]) -> Reply:
    top, files = gallery(banner)
    return SporkLayout(*top, *items, accent_colour=GOLD), files


def icon_for(kind: str) -> str:
    return f"spork_{kind}"


def mines_left(spork: Spork) -> str:
    if spork.durability is None:
        return "Never breaks"
    return f"Breaks in {plural(spork.durability):mine}"


def drawer_lines(wallet: Wallet) -> list[str]:
    equipped = wallet.equipped
    if equipped is None:
        lines = ["Nothing in hand"]
    else:
        powers = " · Superpowers on" if wallet.superpowers else ""
        lines = [lead(icon_for(equipped.kind), f"**{equipped.name}** in hand · {mines_left(equipped)}{powers}")]
    spares = [spork for spork in wallet.sporks if spork.tier is not None and spork.id != wallet.equipped_id]
    for tier in reversed(TIERS):
        owned = sorted((spork for spork in spares if spork.kind == tier.key), key=lambda spork: -(spork.durability or 0))
        if not owned:
            continue
        if tier.durability is None:
            lines.append(lead(icon_for(tier.key), count_of(len(owned), tier.key)))
            continue
        meters = " ".join(meter(spork.durability or 0, tier.durability) for spork in owned[:DRAWER_METERS])
        more = f" +{len(owned) - DRAWER_METERS}" if len(owned) > DRAWER_METERS else ""
        lines.append(lead(icon_for(tier.key), f"{count_of(len(owned), tier.key)} {meters}{more}"))
    cursed = Counter(spork.kind for spork in wallet.sporks if spork.cursed)
    if cursed:
        found = [lead(icon_for(key), count_of(cursed[key], key)) for key in CURSED_BY_KEY if cursed[key]]
        lines.append("Cursed: " + ", ".join(found))
    return lines


def equip_options(wallet: Wallet) -> list[discord.SelectOption]:
    seen: dict[tuple[str, int | None], Spork] = {}
    for spork in sorted(wallet.sporks, key=lambda spork: spork.strength, reverse=True):
        if spork.tier is not None and spork.id != wallet.equipped_id:
            seen.setdefault((spork.kind, spork.durability), spork)
    return [
        discord.SelectOption(
            label=spork.name, value=str(spork.id), description=mines_left(spork), emoji=emote(icon_for(spork.kind))
        )
        for spork in list(seen.values())[:25]
    ]


def rank_progress(worth: int) -> float:
    upcoming = next_rank(worth)
    if upcoming is None:
        return 1.0
    floor = max(threshold for threshold, _ in RANKS if threshold <= worth)
    return (worth - floor) / (upcoming[0] - floor)


def streak_alive(wallet: Wallet, today: datetime.date) -> bool:
    return wallet.daily_on is not None and wallet.daily_on >= today - datetime.timedelta(days=1)


def lore_icon(key: str) -> str:
    return LORE_ICONS.get(key, icon_for(key))


def lore_tag(key: str, entry: Lore, locked: bool) -> str:
    if locked:
        return "Locked"
    tier = TIER_BY_KEY.get(key)
    if tier is not None:
        lasts = f"Lasts {plural(tier.durability):mine}" if tier.durability else "Never breaks"
        return f"Mines x{tier.multiplier:g} · {lasts}"
    if key in CURSED_BY_KEY:
        return "Cursed"
    return entry.tag


def lore_key(text: str) -> str | None:
    wanted = text.strip().casefold()
    exact = next((key for key, entry in LORE.items() if wanted in (key, entry.title.casefold())), None)
    return exact or next((key for key, entry in LORE.items() if wanted in entry.title.casefold()), None)


class Economy(commands.Cog, description="Ð, sporks and the Spork Exchange. It's all fake money"):
    def __init__(self, bot: SporkBot) -> None:
        self.bot = bot
        self.store = EconomyStore(bot.pool)
        self.flavor = Flavor()
        self.rng = random.Random()
        self.ticks: list[Tick] = []
        self._tick_lock = asyncio.Lock()
        self._doge = TTLCache(ttl=DOGE_CACHE_SECONDS, max_size=1)
        self._pressed = TTLCache(ttl=PRESS_COOLDOWN, max_size=4096)
        self._emotes: asyncio.Task[None] | None = None

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(EconomyButton, EquipSelect, GoSelect, LoreSelect)
        self.tick.start()
        self._emotes = asyncio.create_task(self.load_emotes())
        await asyncio.to_thread(banners.warm)

    async def cog_unload(self) -> None:
        self.bot.remove_dynamic_items(EconomyButton, EquipSelect, GoSelect, LoreSelect)
        self.tick.cancel()
        if self._emotes is not None:
            self._emotes.cancel()

    async def load_emotes(self) -> None:
        # the bot's own emojis, made from the banner art the first time and reused after
        try:
            have = {found.name: found for found in await self.bot.fetch_application_emojis()}
            for name in banners.ICONS:
                found = have.get(name)
                if found is None:
                    image = await asyncio.to_thread(banners.icon, name)
                    found = await self.bot.create_application_emoji(name=name, image=image)
                    _logger.info(f"Made the {name} emoji")
                EMOTES[name] = str(found)
        except discord.HTTPException as exc:
            _logger.warning(f"Economy emojis unavailable, cards go without them: {exc!r}")

    def prices(self) -> dict[str, int]:
        if self.ticks:
            return dict(self.ticks[-1].prices)
        return {tier.key: tier.price for tier in TIERS}

    async def doge_change(self) -> float | None:
        cached = self._doge.get("change")
        if cached is not None:
            return cached
        try:
            timeout = aiohttp.ClientTimeout(total=DOGE_TIMEOUT)
            async with self.bot.session.get(DOGE_URL, timeout=timeout) as response:
                response.raise_for_status()
                data = await response.json()
            change = float(data["dogecoin"]["usd_24h_change"])
        except (aiohttp.ClientError, TimeoutError, KeyError, TypeError, ValueError) as exc:
            _logger.info(f"Dogecoin price unavailable, the exchange walks on its own: {exc!r}")
            return None
        if not math.isfinite(change):
            return None
        self._doge.set("change", change)
        return change

    async def advance(self, *, force: bool = False) -> None:
        async with self._tick_lock:
            now = discord.utils.utcnow()
            latest = self.ticks[-1] if self.ticks else None
            if not force and latest is not None and now - latest.at < TICK / 2:
                return
            tick = next_tick(latest, self.rng, await self.doge_change(), now)
            if await self.store.add_tick(tick):
                self.ticks.append(tick)
                del self.ticks[:-TICKS_SHOWN]
                await self.store.prune_ticks(TICKS_KEPT)
            else:
                self.ticks = await self.store.ticks(TICKS_SHOWN)

    @tasks.loop(seconds=TICK.total_seconds())
    async def tick(self) -> None:
        await self.advance()

    @tick.before_loop
    async def before_tick(self) -> None:
        await self.bot.wait_until_ready()
        self.ticks = await self.store.ticks(TICKS_SHOWN)
        latest = self.ticks[-1] if self.ticks else None
        if latest is None or discord.utils.utcnow() - latest.at >= TICK:
            await self.advance(force=True)

    @tick.error
    async def tick_error(self, error: BaseException) -> None:
        _logger.error("Spork Exchange tick failed", exc_info=error)

    async def deny(self, target: Target, text: str) -> None:
        if isinstance(target, discord.Interaction):
            if target.response.is_done():
                await target.followup.send(text, ephemeral=True)
            else:
                await target.response.send_message(text, ephemeral=True)
            return
        await target.send(text, ephemeral=True, allowed_mentions=QUIET)

    async def act[T](
        self, target: Target, run: Callable[[], Awaitable[T]], build: Callable[[T], Awaitable[Reply]]
    ) -> T | None:
        try:
            result = await run()
        except EconomyError as error:
            await self.deny(target, refusal_text(error))
            return None
        if isinstance(target, discord.Interaction):
            # buttons and selects turn the card they were on into the new one
            await target.response.defer()
            view, files = await build(result)
            await target.edit_original_response(view=view, attachments=files, allowed_mentions=QUIET)
        else:
            await target.defer()
            view, files = await build(result)
            await target.send(view=view, files=files, allowed_mentions=QUIET)
        return result

    async def press(self, interaction: discord.Interaction, action: str, arg: str) -> None:
        member = interaction.user
        if not isinstance(member, discord.Member):
            await interaction.response.send_message("That only works in a server.", ephemeral=True)
            return
        if action != "mine" and self._pressed.get(member.id):
            await interaction.response.send_message("Slow down a sec.", ephemeral=True)
            return
        self._pressed.set(member.id, True)
        if action == "mine":
            await self.do_mine(interaction, member)
        elif action == "daily":
            await self.do_daily(interaction, member)
        elif action == "wallet":
            await self.do_wallet(interaction, member, member)
        elif action == "top":
            await self.do_top(interaction, member)
        elif action == "search" and arg in SEARCH_SPOTS:
            await self.do_search(interaction, member, arg)
        elif action == "search":
            await self.do_search_menu(interaction, member)
        elif action == "hack":
            await self.do_hack(interaction, member)
        elif action == "beg":
            await self.do_beg(interaction, member)
        elif action == "lore":
            await self.do_lore(interaction, member, arg if arg in LORE else "drawer")
        elif action == "forge" and arg in RECIPE_BY_TIER:
            await self.do_forge(interaction, member, arg)
        elif action == "forge":
            await self.do_forge_menu(interaction, member)
        elif action == "buy" and arg:
            await self.trade(interaction, member, "buy", arg)
        elif action == "sell" and arg:
            await self.trade(interaction, member, "sell", arg)
        elif action == "sell":
            await self.do_sell(interaction, member)
        elif action == "sellall":
            await self.sell_spares(interaction, member)
        else:
            await self.do_market(interaction, member)

    async def equip(self, interaction: discord.Interaction, spork_id: int) -> None:
        member = interaction.user
        if not isinstance(member, discord.Member):
            return

        async def run() -> Wallet:
            return await self.store.equip(member.id, spork_id, discord.utils.utcnow())

        async def build(wallet: Wallet) -> Reply:
            return await self.wallet_card(member, member, wallet)

        await self.act(interaction, run, build)

    async def trade(
        self, interaction: discord.Interaction, member: discord.Member, side: Literal["buy", "sell"], kind: str
    ) -> None:
        trade = self.store.buy if side == "buy" else self.store.sell

        async def run() -> TradeResult:
            return await trade(member.id, kind, 1, self.prices(), discord.utils.utcnow())

        async def build(result: TradeResult) -> Reply:
            line = self.flavor.line(side, member.id, sporks=count_of(result.count, result.kind), amount=doge(result.amount))
            notice = f"{line}\n-# {doge(result.balance)} left"
            if side == "buy":
                return await self.market_card(member, notice)
            return await self.sell_card(member, notice)

        await self.act(interaction, run, build)

    async def sell_spares(self, interaction: discord.Interaction, member: discord.Member) -> None:
        async def run() -> TradeResult:
            return await self.store.sell_spares(member.id, self.prices(), discord.utils.utcnow())

        async def build(result: TradeResult) -> Reply:
            line = self.flavor.line("sell", member.id, sporks=f"{plural(result.count):spork}", amount=doge(result.amount))
            return await self.sell_card(member, f"{line}\n-# {doge(result.balance)} left")

        await self.act(interaction, run, build)

    async def wallet_card(self, viewer: discord.Member, member: discord.Member, wallet: Wallet) -> Reply:
        own = viewer.id == member.id
        worth = wallet.net_worth(self.prices())
        upcoming = next_rank(worth)
        equipped = wallet.equipped
        banner = await banners.build(
            banners.wallet,
            rank_title(worth),
            wallet.balance,
            worth,
            round(rank_progress(worth), 2),
            equipped.kind if equipped else None,
        )
        today = discord.utils.utcnow().date()
        footer = [f"{doge(upcoming[0] - worth)} to {upcoming[1]}" if upcoming else "Top rank"]
        if streak_alive(wallet, today) and wallet.daily_streak > 1:
            footer.append(f"{wallet.daily_streak}-day streak")
        footer.append("Global wallet")
        heading = "### Your drawer" if own else f"### {member.display_name}'s drawer"
        text = "\n".join([heading, *drawer_lines(wallet), "-# " + " · ".join(footer)])
        items: list[ui.Item[Any]] = [ui.TextDisplay(text)]
        owner = viewer.id
        options = equip_options(wallet) if own else []
        if options:
            items.append(row(EquipSelect(owner, options)))
        daily_style = "grey" if own and wallet.daily_on == today else "green"
        items.append(row(button(owner, "mine", style="primary"), button(owner, "daily", style=daily_style)))
        items.append(nav(owner, "wallet"))
        return card(banner, *items)

    async def market_card(self, member: discord.Member, notice: str | None = None) -> Reply:
        ticks = self.ticks or [Tick(0, discord.utils.utcnow(), self.prices())]
        latest, first = ticks[-1], ticks[0]
        listed = [tier for tier in TIERS if not tier.hidden]
        quotes = tuple(
            (tier.short, latest.prices[tier.key], round(change_percent(latest.prices[tier.key], first.prices[tier.key]), 1))
            for tier in listed
        )
        banner = await banners.build(banners.market, quotes, latest.event.text if latest.event else None)
        items: list[ui.Item[Any]] = [ui.TextDisplay(notice)] if notice else []
        for tier in listed:
            series = [tick.prices[tier.key] for tick in ticks]
            change = change_percent(series[-1], series[0])
            sign = "+" if change > 0 else ""
            text = ui.TextDisplay(
                lead(icon_for(tier.key), f"**{tier.short}** · {doge(series[-1])} · {sign}{change:.1f}%")
                + f"\n`{sparkline(series)}`"
            )
            if tier.buyable:
                items.append(ui.Section[Any](text, accessory=button(member.id, "buy", tier.key, style="green")))
            else:
                items.append(text)
        items.append(ui.TextDisplay(f"-# Prices change {ts(latest.at + TICK):R}"))
        items.append(row(button(member.id, "sell")))
        items.append(nav(member.id, "market"))
        return card(banner, *items)

    async def sell_card(self, member: discord.Member, notice: str | None = None) -> Reply:
        wallet = await self.store.wallet(member.id, discord.utils.utcnow())
        sporks = wallet.sporks if wallet else ()
        prices = self.prices()
        items: list[ui.Item[Any]] = [ui.TextDisplay("### Sell" + (f"\n{notice}" if notice else ""))]
        for tier in TIERS:
            owned = [spork for spork in sporks if spork.kind == tier.key]
            if not owned or tier.hidden:
                continue
            text = ui.TextDisplay(
                lead(icon_for(tier.key), f"**{count_of(len(owned), tier.key)}** · worth {doge(sell_value(owned, prices))}")
            )
            items.append(ui.Section[Any](text, accessory=button(member.id, "sell", tier.key, label="Sell 1")))
        if len(items) == 1:
            items.append(ui.TextDisplay("Nothing to sell."))
        items.append(row(button(member.id, "sellall", style="green"), button(member.id, "market")))
        items.append(nav(member.id))
        return card(None, *items)

    async def do_daily(self, target: Target, member: discord.Member) -> None:
        async def run() -> DailyResult:
            return await self.store.claim_daily(member.id, discord.utils.utcnow(), self.rng)

        async def build(result: DailyResult) -> Reply:
            if result.reset:
                line = self.flavor.line("daily_reset", member.id, amount=doge(result.amount))
            else:
                line = self.flavor.line("daily", member.id, amount=doge(result.amount), streak=result.streak)
            banner = await banners.build(banners.daily, result.amount, result.streak, result.before)
            footer = f"{lead('doge', doge(result.balance))} · {lead('daily', f'{result.streak}-day streak')}"
            return card(
                banner,
                ui.TextDisplay(f"{line}\n-# {footer}"),
                row(button(member.id, "mine", style="primary")),
                nav(member.id, "daily"),
            )

        await self.act(target, run, build)

    async def do_mine(self, target: Target, member: discord.Member) -> None:
        async def run() -> MineResult:
            return await self.store.mine(member.id, discord.utils.utcnow(), self.rng)

        async def build(result: MineResult) -> Reply:
            amount = doge(result.amount)
            spork = result.spork
            if result.jackpot:
                line = self.flavor.line("mine_jackpot", member.id, amount=amount)
            elif spork is None:
                line = self.flavor.line("mine_hands", member.id, amount=amount)
            elif result.snapped:
                line = self.flavor.line("mine_snapped", member.id, amount=amount, spork=spork.name)
            else:
                line = self.flavor.line("mine", member.id, amount=amount, spork=spork.name)
            footer = [lead("doge", doge(result.balance))]
            if spork is not None and spork.durability is not None and not result.snapped:
                footer.append(lead(icon_for(spork.kind), mines_left(spork)))
            elif result.snapped:
                footer.append(f"Your {spork.name if spork else 'spork'} snapped")
            banner = await banners.build(
                banners.mine, result.amount, spork.kind if spork else None, result.snapped, result.jackpot
            )
            again = button(member.id, "mine", label="Mine again", style="primary")
            return card(banner, ui.TextDisplay(f"{line}\n-# {' · '.join(footer)}"), row(again), nav(member.id, "mine"))

        await self.act(target, run, build)

    async def do_wallet(self, target: Target, viewer: discord.Member, member: discord.Member) -> None:
        async def run() -> Wallet:
            create = member.id == viewer.id
            wallet = await self.store.wallet(member.id, discord.utils.utcnow(), create=create)
            if wallet is None:
                raise EconomyError("no_wallet")
            return wallet

        async def build(wallet: Wallet) -> Reply:
            return await self.wallet_card(viewer, member, wallet)

        await self.act(target, run, build)

    async def do_market(self, target: Target, member: discord.Member) -> None:
        async def run() -> list[Tick]:
            if not self.ticks:
                raise EconomyError("market_closed")
            return list(self.ticks)

        async def build(_: list[Tick]) -> Reply:
            return await self.market_card(member)

        await self.act(target, run, build)

    async def do_sell(self, target: Target, member: discord.Member) -> None:
        async def run() -> None:
            return None

        async def build(_: None) -> Reply:
            return await self.sell_card(member)

        await self.act(target, run, build)

    async def do_forge_menu(self, target: Target, member: discord.Member) -> None:
        async def run() -> Wallet | None:
            return await self.store.wallet(member.id, discord.utils.utcnow())

        async def build(wallet: Wallet | None) -> Reply:
            owned = Counter(spork.kind for spork in wallet.sporks) if wallet else Counter()
            balance = wallet.balance if wallet else 0
            items: list[ui.Item[Any]] = [ui.TextDisplay("### Forge\nMelt 3 of the same spork for a shot at a better one.")]
            for recipe in RECIPES:
                have = owned[recipe.tier]
                ready = have >= FORGE_INPUTS and balance >= recipe.fee
                forge = button(member.id, "forge", recipe.tier, style="primary" if ready else "grey")
                text = lead(
                    icon_for(recipe.result),
                    f"**{TIER_BY_KEY[recipe.tier].short} → {TIER_BY_KEY[recipe.result].short}**\n"
                    f"{doge(recipe.fee)} · {round(recipe.odds * 100)}% chance · you have {have}",
                )
                items.append(ui.Section[Any](ui.TextDisplay(text), accessory=forge))
            items.append(nav(member.id, "forge"))
            return SporkLayout(*items, accent_colour=GOLD), []

        await self.act(target, run, build)

    async def do_forge(self, target: Target, member: discord.Member, kind: str) -> None:
        async def run() -> ForgeResult:
            return await self.store.forge(member.id, kind, discord.utils.utcnow(), self.rng)

        async def build(result: ForgeResult) -> Reply:
            made = result.made.name
            secret = result.recipe == SECRET_RECIPE
            if secret:
                line = self.flavor.line("forge_secret", member.id)
            elif result.success:
                line = self.flavor.line("forge_win", member.id, tier=made)
            elif result.made.kind == "spoon":
                line = self.flavor.line("forge_spoon", member.id)
            else:
                line = self.flavor.line("forge_fail", member.id, tier=TIER_BY_KEY[result.recipe.result].name, item=made)
            text = ui.TextDisplay(f"{line}\n-# Cost {doge(result.recipe.fee)} · {doge(result.balance)} left")
            sub = "Secret recipe" if secret else f"{FORGE_INPUTS} {TIER_BY_KEY[result.recipe.tier].name}s"
            banner = await banners.build(banners.forge, result.burned, result.made.kind, result.success, sub)
            buttons = [button(member.id, "forge", label="All recipes")]
            if not secret:
                buttons.insert(0, button(member.id, "forge", result.recipe.tier, label="Forge again", style="primary"))
            return card(banner, text, row(*buttons), nav(member.id))

        result = await self.act(target, run, build)
        channel = target.channel
        if result is not None and result.made.kind in banners.LEGENDS and isinstance(channel, discord.abc.Messageable):
            name = banners.safe_name(member.display_name, member.name)
            line = self.flavor.line(result.made.kind, member.guild.id, name=member.mention)
            view, files = card(await banners.build(banners.legend, result.made.kind, name), ui.TextDisplay(line))
            await channel.send(view=view, files=files, allowed_mentions=QUIET)

    async def do_top(self, target: Target, member: discord.Member) -> None:
        guild = member.guild

        async def run() -> list[tuple[int, int]]:
            people = [found.id for found in guild.members if not found.bot]
            board = await self.store.leaderboard(people, TOP_SIZE)
            if not board:
                raise EconomyError("no_board")
            return board

        async def build(board: list[tuple[int, int]]) -> Reply:
            names: list[str] = []
            for user_id, _ in board[:3]:
                found = guild.get_member(user_id)
                names.append(banners.safe_name(found.display_name, found.name) if found else "someone")
            lines = [f"{place}. <@{user_id}> · {doge(balance)}" for place, (user_id, balance) in enumerate(board, 1)]
            banner = await banners.build(banners.top, tuple(names))
            return card(
                banner,
                ui.TextDisplay("\n".join(lines)),
                row(button(member.id, "wallet", style="primary")),
                nav(member.id, "top"),
            )

        await self.act(target, run, build)

    async def do_search_menu(self, target: Target, member: discord.Member) -> None:
        async def run() -> list[str]:
            return search_spots(self.rng)

        async def build(spots: list[str]) -> Reply:
            primary = discord.ButtonStyle.primary
            picks = [EconomyButton(member.id, "search", key, label=SEARCH_SPOTS[key][0], style=primary) for key in spots]
            return card(None, ui.TextDisplay("### Where do you look?"), row(*picks), nav(member.id, "search"))

        await self.act(target, run, build)

    async def do_search(self, target: Target, member: discord.Member, spot: str) -> None:
        label, place = SEARCH_SPOTS[spot]

        async def run() -> SearchResult:
            return await self.store.search(member.id, discord.utils.utcnow(), self.rng)

        async def build(result: SearchResult) -> Reply:
            amount = doge(result.amount)
            found = result.found
            if result.busted:
                line = self.flavor.line("search_bust", member.id, place=place, amount=amount)
            elif found is not None:
                line = self.flavor.line("search_find", member.id, place=place, amount=amount, item=found.name)
            else:
                line = self.flavor.line("search", member.id, place=place, amount=amount)
            banner = await banners.build(banners.search, result.amount, result.busted, found.kind if found else None, label)
            again = button(member.id, "search", label="Search again", style="primary")
            text = ui.TextDisplay(f"{line}\n-# {lead('doge', doge(result.balance))}")
            return card(banner, text, row(again), nav(member.id, "search"))

        await self.act(target, run, build)

    async def do_hack(self, target: Target, member: discord.Member) -> None:
        mark = self.rng.choice(HACK_TARGETS)

        async def run() -> HackResult:
            return await self.store.hack(member.id, discord.utils.utcnow(), self.rng)

        async def build(result: HackResult) -> Reply:
            pool = "hack_win" if result.success else "hack_fail"
            line = self.flavor.line(pool, member.id, target=mark, amount=doge(result.amount))
            banner = await banners.build(banners.hack, result.amount, result.success, mark)
            again = button(member.id, "hack", label="Hack again", style="primary")
            text = ui.TextDisplay(f"{line}\n-# {lead('doge', doge(result.balance))}")
            return card(banner, text, row(again), nav(member.id, "hack"))

        await self.act(target, run, build)

    async def do_beg(self, target: Target, member: discord.Member) -> None:
        giver = self.rng.choice(BEG_GIVERS)

        async def run() -> BegResult:
            return await self.store.beg(member.id, discord.utils.utcnow(), self.rng)

        async def build(result: BegResult) -> Reply:
            found = result.found
            if found is not None:
                line = self.flavor.line("beg_spork", member.id, giver=giver, item=found.name)
            elif result.amount:
                line = self.flavor.line("beg_win", member.id, giver=giver, amount=doge(result.amount))
            else:
                line = self.flavor.line("beg_no", member.id, giver=giver)
            banner = await banners.build(banners.beg, result.amount, found.kind if found else None, giver)
            again = button(member.id, "beg", label="Beg again", style="primary")
            text = ui.TextDisplay(f"{line}\n-# {lead('doge', doge(result.balance))}")
            return card(banner, text, row(again), nav(member.id, "beg"))

        await self.act(target, run, build)

    async def do_lore(self, target: Target, member: discord.Member, key: str) -> None:
        async def run() -> bool:
            wallet = await self.store.wallet(member.id, discord.utils.utcnow())
            return wallet is not None and any(spork.kind == LORE_SECRET for spork in wallet.sporks)

        async def build(unlocked: bool) -> Reply:
            locked = key == LORE_SECRET and not unlocked
            entry = LORE_LOCKED if locked else LORE[key]
            banner = await banners.build(banners.lore, key, entry.title, lore_tag(key, entry, locked), locked)
            text = ui.TextDisplay(f"### {entry.title}\n{entry.text}")
            return card(banner, text, row(LoreSelect(member.id, key, unlocked)), nav(member.id, "lore"))

        await self.act(target, run, build)

    @commands.hybrid_command(aliases=["bal", "balance"])
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    @app_commands.describe(user="Whose wallet to see, defaults to yours")
    async def wallet(
        self, ctx: GuildContext, *, user: app_commands.Transform[discord.Member, Someone] | None = None
    ) -> None:
        """Shows your Ð, rank and sporks

        Parameters
        ----------
        user : discord.Member | None, optional
            Whose wallet to see, defaults to yours
        """
        if user is None and ctx.interaction is None and ctx.current_argument:
            # an optional member that doesn't match falls through to None instead of failing
            raise commands.MemberNotFound(ctx.current_argument)
        member = user or ctx.author
        if member.bot:
            await self.deny(ctx, refusal("bot"))
            return
        await self.do_wallet(ctx, ctx.author, member)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    async def daily(self, ctx: GuildContext) -> None:
        """Collects your daily Ð"""
        await self.do_daily(ctx, ctx.author)

    @commands.hybrid_command()
    @commands.guild_only()
    async def mine(self, ctx: GuildContext) -> None:
        """Mines Ð with your equipped spork"""
        await self.do_mine(ctx, ctx.author)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    async def market(self, ctx: GuildContext) -> None:
        """Shows spork prices, with buttons to buy and sell"""
        await self.do_market(ctx, ctx.author)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    @app_commands.describe(spork="The sporks to melt, or leave it empty to see every recipe")
    async def forge(self, ctx: GuildContext, *, spork: str | None = None) -> None:
        """Melts 3 sporks into a better one, if you're lucky

        Parameters
        ----------
        spork : str | None, optional
            The sporks to melt, or leave it empty to see every recipe
        """
        word = (spork or "").lower().removesuffix("sporks").removesuffix("spork").strip()
        if not word:
            await self.do_forge_menu(ctx, ctx.author)
            return
        kind = next((key for key, tier in TIER_BY_KEY.items() if word in (key, tier.short.lower())), word)
        await self.do_forge(ctx, ctx.author, kind)

    @forge.autocomplete("spork")
    async def forge_spork(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        typed = current.lower()
        return [choice for choice in FORGE_CHOICES if typed in choice.name.lower()]

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    @app_commands.describe(user="Who gets the Ð", amount="How much to send")
    async def pay(self, ctx: GuildContext, user: app_commands.Transform[discord.Member, Someone], amount: int) -> None:
        """Sends Ð to someone, minus a 2% tax

        Parameters
        ----------
        user : discord.Member
            Who gets the Ð
        amount : int
            How much to send
        """
        if user.bot:
            await self.deny(ctx, refusal("bot"))
            return

        async def run() -> PayResult:
            return await self.store.pay(ctx.author.id, user.id, amount, discord.utils.utcnow())

        async def build(result: PayResult) -> Reply:
            line = self.flavor.line("pay", ctx.author.id, amount=doge(result.amount), tax=doge(result.tax))
            text = ui.TextDisplay(f"{line}\n-# Sent to {user.mention} · {doge(result.balance)} left")
            return card(await banners.build(banners.pay, result.amount, result.tax), text, nav(ctx.author.id))

        await self.act(ctx, run, build)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    @app_commands.describe(user="Who to steal from")
    async def yoink(self, ctx: GuildContext, user: app_commands.Transform[discord.Member, Someone]) -> None:
        """Tries to steal Ð from someone, and you pay them if you get caught

        Parameters
        ----------
        user : discord.Member
            Who to steal from
        """
        if user.bot:
            await self.deny(ctx, refusal("bot"))
            return

        async def run() -> YoinkResult:
            return await self.store.yoink(ctx.author.id, user.id, self.prices(), discord.utils.utcnow(), self.rng)

        async def build(result: YoinkResult) -> Reply:
            amount = doge(result.amount)
            if result.success:
                line = self.flavor.line("yoink_win", ctx.author.id, amount=amount)
                footer = f"From {user.mention} · {lead('doge', doge(result.balance))}"
            else:
                until = result.drawer_until or discord.utils.utcnow()
                minutes = max(1, round((until - discord.utils.utcnow()).total_seconds() / 60))
                line = self.flavor.line("yoink_caught", ctx.author.id, minutes=minutes, fine=amount)
                footer = f"Paid to {user.mention} · Out {ts(until):R} · {lead('doge', doge(result.balance))}"
            banner = await banners.build(banners.yoink, result.amount, not result.success)
            return card(banner, ui.TextDisplay(f"{line}\n-# {footer}"), nav(ctx.author.id))

        await self.act(ctx, run, build)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    async def top(self, ctx: GuildContext) -> None:
        """Shows the richest people here"""
        await self.do_top(ctx, ctx.author)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    async def search(self, ctx: GuildContext) -> None:
        """Looks somewhere for Ð, and sometimes a spork"""
        await self.do_search_menu(ctx, ctx.author)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    async def hack(self, ctx: GuildContext) -> None:
        """Hacks a computer for Ð, and you pay a fine if you get traced"""
        await self.do_hack(ctx, ctx.author)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    async def beg(self, ctx: GuildContext) -> None:
        """Asks around for spare Ð"""
        await self.do_beg(ctx, ctx.author)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    @app_commands.describe(entry="What to read about")
    async def lore(self, ctx: GuildContext, *, entry: str | None = None) -> None:
        """Reads up on the Drawer, its money and its sporks

        Parameters
        ----------
        entry : str | None, optional
            What to read about
        """
        key = lore_key(entry) if entry and entry.strip() else "drawer"
        if key is None:
            await self.deny(ctx, refusal("no_lore"))
            return
        await self.do_lore(ctx, ctx.author, key)

    @lore.autocomplete("entry")
    async def lore_entry(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        typed = current.casefold()
        return [choice for choice in LORE_CHOICES if typed in choice.name.casefold()][:25]


async def setup(bot: SporkBot) -> None:
    await bot.add_cog(Economy(bot))
