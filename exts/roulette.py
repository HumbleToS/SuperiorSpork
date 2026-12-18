from __future__ import annotations

import asyncio
import datetime
import io
import logging
import random
import secrets
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import discord
from discord import ui
from discord.ext import commands, tasks

from .utils import banners, felt
from .utils.economy import EconomyError, EconomyStore, doge
from .utils.flavor import Flavor, refusal, refusal_text
from .utils.layouts import SporkLayout
from .utils.roulette import (
    COMMEMORATIVE,
    OUTSIDE,
    Bet,
    PlacedBet,
    RouletteStore,
    Settlement,
    colour,
    merge,
    outside_bet,
    pick_bet,
    seed_hash,
    spin,
)
from .utils.time import ts
from .utils.tuning import (
    BETTING_SECONDS,
    CHIPS,
    COMMAND_COOLDOWN,
    DEFAULT_CHIP,
    HISTORY_SIZE,
    MAX_TABLES,
    ROUND_KEEP,
    TABLE_DEBOUNCE,
    TIER_BY_KEY,
)

if TYPE_CHECKING:
    import re
    from collections.abc import Coroutine, Sequence

    from bot import Spork as SporkBot

    from .utils.context import GuildContext
    from .utils.felt import Spot
    from .utils.roulette import OpenRound

    Reply = tuple[SporkLayout, list[discord.File]]

_logger = logging.getLogger(__name__)

GOLD = discord.Colour(0xC2A633)
QUIET = discord.AllowedMentions.none()
PLAYERS_SHOWN = 8
BETS_SHOWN = 12
TABLE_LABELS = {"bet": "Bet", "spin": "Spin now", "verify": "Verify", "new": "New round"}
SLIP_ROWS: tuple[tuple[str, ...], ...] = (
    ("red", "black", "odd", "even", "number"),
    ("low", "high", "dozen1", "dozen2", "dozen3"),
    ("column1", "column2", "column3"),
    ("undo", "clear", "double", "repeat"),
)
SLIP_LABELS = {"number": "Numbers", "undo": "Undo", "clear": "Clear", "double": "Double", "repeat": "Repeat"}


@dataclass
class Table:
    round_id: int
    guild_id: int
    channel_id: int
    opener_id: int
    seed: bytes
    result: int
    closes_at: datetime.datetime
    history: tuple[int, ...]  # newest first
    line: str
    message_id: int | None = None
    bets: list[PlacedBet] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    spin_now: bool = False
    closing: bool = False
    spin: asyncio.Task[banners.Banner | None] | None = None
    task: asyncio.Task[None] | None = None


def roulette(interaction: discord.Interaction) -> Roulette | None:
    cog = interaction.client.get_cog("Roulette") if isinstance(interaction.client, commands.Bot) else None
    return cog if isinstance(cog, Roulette) else None


class TableButton(ui.DynamicItem[ui.Button[Any]], template=r"spork:rt:(?P<action>bet|spin|verify|new):(?P<round>\d+)"):
    def __init__(self, action: str, round_id: int) -> None:
        style = discord.ButtonStyle.primary if action in ("bet", "new") else discord.ButtonStyle.secondary
        super().__init__(ui.Button(label=TABLE_LABELS[action], style=style, custom_id=f"spork:rt:{action}:{round_id}"))
        self.action = action
        self.round_id = round_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item[Any], match: re.Match[str], /
    ) -> TableButton:
        return cls(match["action"], int(match["round"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = roulette(interaction)
        if cog is not None:
            await cog.table_press(interaction, self.action, self.round_id)


class SlipButton(ui.DynamicItem[ui.Button[Any]], template=r"spork:rs:(?P<round>\d+):(?P<chip>\d+):(?P<action>[a-z0-9]+)"):
    def __init__(self, round_id: int, chip: int, action: str) -> None:
        label = SLIP_LABELS.get(action) or (OUTSIDE[action][1] if action in OUTSIDE else action.title())
        style = discord.ButtonStyle.danger if action == "red" else discord.ButtonStyle.secondary
        super().__init__(ui.Button(label=label, style=style, custom_id=f"spork:rs:{round_id}:{chip}:{action}"))
        self.round_id = round_id
        self.chip = chip
        self.action = action

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item[Any], match: re.Match[str], /
    ) -> SlipButton:
        chip = int(match["chip"])
        return cls(int(match["round"]), chip if chip in CHIPS else DEFAULT_CHIP, match["action"])

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = roulette(interaction)
        if cog is not None:
            await cog.slip_press(interaction, self.round_id, self.chip, self.action)


class ChipSelect(ui.DynamicItem[ui.Select[Any]], template=r"spork:rc:(?P<round>\d+)"):
    def __init__(self, round_id: int, chip: int) -> None:
        options = [
            discord.SelectOption(label=f"Chip {doge(value)}", value=str(value), default=value == chip) for value in CHIPS
        ]
        super().__init__(ui.Select(options=options, custom_id=f"spork:rc:{round_id}"))
        self.round_id = round_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: ui.Item[Any], match: re.Match[str], /
    ) -> ChipSelect:
        return cls(int(match["round"]), DEFAULT_CHIP)

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = roulette(interaction)
        values = self.item.values
        chip = int(values[0]) if values and values[0].isdigit() else DEFAULT_CHIP
        if cog is not None:
            await cog.slip_press(interaction, self.round_id, chip if chip in CHIPS else DEFAULT_CHIP, "chip")


class NumberModal(ui.Modal):
    def __init__(self, cog: Roulette, round_id: int, chip: int) -> None:
        super().__init__(title=f"{doge(chip)} on numbers", timeout=BETTING_SECONDS * 2)
        self.cog = cog
        self.round_id = round_id
        self.chip = chip
        self.numbers: ui.TextInput[Any] = ui.TextInput(placeholder="17, or 17 18, or 7-12", max_length=24)
        self.add_item(ui.Label(text="Numbers", component=self.numbers))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.slip_number(interaction, self.round_id, self.chip, self.numbers.value)


def row(*items: ui.Item[Any]) -> ui.ActionRow[Any]:
    return ui.ActionRow[Any](*items)


def card(banner: banners.Banner | None, *items: ui.Item[Any]) -> Reply:
    if banner is None:
        return SporkLayout(*items, accent_colour=GOLD), []
    gallery = ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{banner.filename}"))
    return SporkLayout(gallery, *items, accent_colour=GOLD), [discord.File(io.BytesIO(banner.data), banner.filename)]


def table_spots(bets: Sequence[PlacedBet]) -> tuple[Spot, ...]:
    totals: dict[tuple[str, tuple[int, ...]], int] = {}
    players: dict[tuple[str, tuple[int, ...]], set[int]] = {}
    for placed in bets:
        spot = placed.bet.spot
        totals[spot] = totals.get(spot, 0) + placed.bet.amount
        players.setdefault(spot, set()).add(placed.user_id)
    return tuple((kind, numbers, total, len(players[kind, numbers])) for (kind, numbers), total in totals.items())


def player_lines(bets: Sequence[PlacedBet]) -> list[str]:
    staked: dict[int, int] = {}
    for placed in bets:
        staked[placed.user_id] = staked.get(placed.user_id, 0) + placed.bet.amount
    ranked = sorted(staked.items(), key=lambda item: -item[1])
    lines = [f"<@{user_id}> {doge(total)}" for user_id, total in ranked[:PLAYERS_SHOWN]]
    if len(ranked) > PLAYERS_SHOWN:
        lines.append(f"-# +{len(ranked) - PLAYERS_SHOWN} more")
    return lines or ["No bets yet."]


def payout_lines(settlement: Settlement) -> list[str]:
    ranked = sorted(settlement.staked, key=lambda user_id: -settlement.net(user_id))
    lines: list[str] = []
    for user_id in ranked[:PLAYERS_SHOWN]:
        net = settlement.net(user_id)
        if net > 0:
            text = f"<@{user_id}> won {doge(net)}"
        elif net < 0:
            text = f"<@{user_id}> lost {doge(-net)}"
        else:
            text = f"<@{user_id}> broke even"
        if user_id in settlement.commemorative:
            text += f" and a {TIER_BY_KEY[COMMEMORATIVE].name}"
        lines.append(text)
    if len(ranked) > PLAYERS_SHOWN:
        lines.append(f"-# +{len(ranked) - PLAYERS_SHOWN} more")
    return lines


def result_title(result: int) -> str:
    return "0 · The Ð pocket" if result == 0 else f"{result} {colour(result).title()}"


def slip_view(round_id: int, chip: int, mine: Sequence[Bet], balance: int, notice: str | None) -> SporkLayout:
    merged = merge(mine)
    down = sum(bet.amount for bet in merged)
    shown = " · ".join(f"{bet.label} {doge(bet.amount)}" for bet in merged[:BETS_SHOWN])
    if len(merged) > BETS_SHOWN:
        shown += f" · +{len(merged) - BETS_SHOWN} more"
    lines = [f"**Your bets** · {doge(down)} down · {doge(balance)} left", shown or "Nothing down yet."]
    if notice:
        lines.append(f"**{notice}**")
    rows = [row(*(SlipButton(round_id, chip, action) for action in actions)) for actions in SLIP_ROWS]
    return SporkLayout(ui.TextDisplay("\n".join(lines)), row(ChipSelect(round_id, chip)), *rows, accent_colour=GOLD)


class Roulette(commands.Cog, description="Spork Royale, a roulette table for your Ð"):
    def __init__(self, bot: SporkBot) -> None:
        self.bot = bot
        self.store = RouletteStore(bot.pool)
        self.wallets = EconomyStore(bot.pool)
        self.flavor = Flavor()
        self.rng = random.Random()
        self.tables: dict[int, Table] = {}  # channel id -> its table
        self._opening = asyncio.Lock()
        self._tasks: set[asyncio.Task[Any]] = set()

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(TableButton, SlipButton, ChipSelect)
        refunded = await self.store.refund_open()
        if refunded:
            _logger.info(f"Refunded {len(refunded)} roulette rounds left open by a restart")
            self.track(self.cable(refunded))
        self.prune.start()
        await asyncio.to_thread(felt.warm)

    async def cog_unload(self) -> None:
        self.bot.remove_dynamic_items(TableButton, SlipButton, ChipSelect)
        self.prune.cancel()
        for task in self._tasks:
            task.cancel()

    def track[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def table_for(self, round_id: int) -> Table | None:
        return next((table for table in self.tables.values() if table.round_id == round_id), None)

    def cannot_open(self, channel_id: int, permissions: discord.Permissions) -> str | None:
        if channel_id in self.tables:
            return "table_open"
        if len(self.tables) >= MAX_TABLES:
            return "tables_full"
        if not (permissions.view_channel and permissions.attach_files):
            return "table_perms"
        return None

    async def open_table(self, guild_id: int, channel_id: int, opener_id: int) -> Table:
        seed = secrets.token_bytes(32)
        now = discord.utils.utcnow()
        round_id = await self.store.open_round(guild_id, channel_id, opener_id, seed, now)
        history = tuple(await self.store.history(channel_id, HISTORY_SIZE))
        table = Table(
            round_id=round_id,
            guild_id=guild_id,
            channel_id=channel_id,
            opener_id=opener_id,
            seed=seed,
            result=spin(seed, round_id),
            closes_at=now + datetime.timedelta(seconds=BETTING_SECONDS),
            history=history,
            line=self.flavor.line("croupier_open", channel_id),
        )
        # the result is fixed the moment the seed is, so the wheel can be drawn while people bet
        table.spin = self.track(banners.build(felt.spin, table.result, self.rng.random(), fresh=True))
        self.tables[channel_id] = table
        return table

    async def start(self, table: Table, message_id: int) -> None:
        table.message_id = message_id
        await self.store.set_message(table.round_id, message_id)
        table.task = self.track(self.run(table))

    async def abandon(self, table: Table) -> None:
        if self.tables.get(table.channel_id) is table:
            del self.tables[table.channel_id]
        if table.spin is not None:
            table.spin.cancel()
        await self.store.refund_open(table.round_id)

    async def betting_card(self, table: Table) -> Reply:
        banner = await banners.build(felt.table, table_spots(table.bets), table.history, fresh=True)
        head = f"### Spork Royale\n{table.line}\nBets close {ts(table.closes_at):R}"
        foot = f"-# Round {table.round_id} · Hash `{seed_hash(table.seed)[:16]}`"
        buttons = row(TableButton("bet", table.round_id), TableButton("spin", table.round_id))
        return card(
            banner, ui.TextDisplay(head), ui.TextDisplay("\n".join(player_lines(table.bets))), ui.TextDisplay(foot), buttons
        )

    async def edit(self, table: Table, reply: Reply) -> None:
        if table.message_id is None:
            return
        view, files = reply
        channel = self.bot.get_partial_messageable(table.channel_id, guild_id=table.guild_id)
        try:
            await channel.get_partial_message(table.message_id).edit(view=view, attachments=files, allowed_mentions=QUIET)
        except discord.HTTPException as exc:
            _logger.info(f"Roulette table {table.round_id} couldn't be edited: {exc}")

    async def run(self, table: Table) -> None:
        try:
            while not table.spin_now:
                left = (table.closes_at - discord.utils.utcnow()).total_seconds()
                if left <= 0:
                    break
                try:
                    await asyncio.wait_for(table.changed.wait(), timeout=left)
                except TimeoutError:
                    break
                table.changed.clear()
                if table.spin_now:
                    break
                table.bets = await self.store.bets(table.round_id)
                await self.edit(table, await self.betting_card(table))
                await asyncio.sleep(
                    min(TABLE_DEBOUNCE, max(0.0, (table.closes_at - discord.utils.utcnow()).total_seconds()))
                )
            await self.close(table)
        except Exception:
            _logger.exception(f"Roulette round {table.round_id} failed, refunding it")
            await self.abandon(table)
            await self.edit(table, self.cable_card(table.round_id, table.channel_id))
        finally:
            if self.tables.get(table.channel_id) is table:
                del self.tables[table.channel_id]

    async def close(self, table: Table) -> None:
        table.closing = True
        settlement = await self.store.settle(table.round_id, table.result, discord.utils.utcnow())
        if settlement is None:
            return
        if not settlement.staked:
            if table.spin is not None:
                table.spin.cancel()
            banner = await banners.build(felt.table, (), table.history, fresh=True)
            line = self.flavor.line("croupier_empty", table.channel_id)
            await self.edit(table, card(banner, ui.TextDisplay(f"### Table closed\n{line}"), self.new_row(table)))
            return
        history = (table.result, *table.history)[:HISTORY_SIZE]
        bets = await self.store.bets(table.round_id)
        landed = self.track(banners.build(felt.table, table_spots(bets), history, table.result, fresh=True))
        wheel = await table.spin if table.spin is not None else None
        if wheel is not None:
            await self.edit(table, card(wheel, ui.TextDisplay(self.flavor.line("croupier_close", table.channel_id))))
            await asyncio.sleep(wheel.length / 1000)
        if any(settlement.returned.values()):
            line = self.flavor.line("croupier_win", table.channel_id, number=table.result)
        elif table.result == 0:
            line = self.flavor.line("croupier_zero", table.channel_id)
        else:
            line = self.flavor.line("croupier_lose", table.channel_id, number=table.result)
        text = f"### {result_title(table.result)}\n{line}\n" + "\n".join(payout_lines(settlement))
        buttons = row(TableButton("new", table.round_id), TableButton("verify", table.round_id))
        await self.edit(
            table, card(await landed, ui.TextDisplay(text), ui.TextDisplay(f"-# Round {table.round_id}"), buttons)
        )

    def new_row(self, table: Table) -> ui.ActionRow[Any]:
        return row(TableButton("new", table.round_id))

    def cable_card(self, round_id: int, channel_id: int) -> Reply:
        line = self.flavor.line("croupier_cable", channel_id)
        return card(None, ui.TextDisplay(f"### Spork Royale\n{line}"), row(TableButton("new", round_id)))

    async def cable(self, rounds: Sequence[OpenRound]) -> None:
        await self.bot.wait_until_ready()
        for open_round in rounds:
            if open_round.message_id is None:
                continue
            view, _ = self.cable_card(open_round.id, open_round.channel_id)
            channel = self.bot.get_partial_messageable(open_round.channel_id, guild_id=open_round.guild_id)
            try:
                await channel.get_partial_message(open_round.message_id).edit(
                    view=view, attachments=[], allowed_mentions=QUIET
                )
            except discord.HTTPException as exc:
                _logger.info(f"Refunded roulette round {open_round.id} couldn't be edited: {exc}")

    async def table_press(self, interaction: discord.Interaction, action: str, round_id: int) -> None:
        if action == "verify":
            await self.verify(interaction, round_id)
            return
        if action == "new":
            await self.new_round(interaction)
            return
        table = self.table_for(round_id)
        if table is None or table.closing:
            await interaction.response.send_message(refusal("bets_closed"), ephemeral=True)
            return
        if action == "bet":
            await interaction.response.defer(ephemeral=True, thinking=True)
            view = await self.slip(round_id, interaction.user.id, DEFAULT_CHIP, None)
            await interaction.followup.send(view=view, ephemeral=True)
            return
        if interaction.user.id != table.opener_id:
            await interaction.response.send_message(refusal("spin_opener"), ephemeral=True)
            return
        if not await self.store.bets(round_id):
            await interaction.response.send_message(refusal("spin_empty"), ephemeral=True)
            return
        table.spin_now = True
        table.changed.set()
        await interaction.response.defer()

    async def new_round(self, interaction: discord.Interaction) -> None:
        guild, channel_id, message = interaction.guild, interaction.channel_id, interaction.message
        if guild is None or channel_id is None or message is None:
            await interaction.response.send_message("That only works in a server.", ephemeral=True)
            return
        problem = self.cannot_open(channel_id, interaction.app_permissions)
        if problem is not None:
            await interaction.response.send_message(refusal(problem), ephemeral=True)
            return
        await interaction.response.defer()
        async with self._opening:
            problem = self.cannot_open(channel_id, interaction.app_permissions)
            if problem is not None:
                await interaction.followup.send(refusal(problem), ephemeral=True)
                return
            table = await self.open_table(guild.id, channel_id, interaction.user.id)
        try:
            view, files = await self.betting_card(table)
            await interaction.edit_original_response(view=view, attachments=files, allowed_mentions=QUIET)
            await self.start(table, message.id)
        except Exception:
            await self.abandon(table)
            raise

    async def verify(self, interaction: discord.Interaction, round_id: int) -> None:
        found = await self.store.round(round_id)
        if found is None or found["status"] != "settled":
            await interaction.response.send_message(refusal("verify_open"), ephemeral=True)
            return
        seed = bytes(found["seed"])
        text = (
            f"**Round {round_id} · {found['result']}**\nSeed `{seed.hex()}`\nHash `{seed_hash(seed)}`\n"
            f'-# The hash is sha256 of the seed. The result is HMAC-SHA256 of "{round_id}:0" keyed with the seed:'
            " its first byte under 222, mod 37."
        )
        await interaction.response.send_message(view=SporkLayout(ui.TextDisplay(text), accent_colour=GOLD), ephemeral=True)

    async def slip(
        self, round_id: int, user_id: int, chip: int, notice: str | None, balance: int | None = None
    ) -> SporkLayout:
        if self.table_for(round_id) is None:
            return SporkLayout(ui.TextDisplay(notice or refusal("table_gone")), accent_colour=GOLD)
        if balance is None:
            wallet = await self.wallets.wallet(user_id, discord.utils.utcnow())
            balance = wallet.balance if wallet else 0
        mine = [placed.bet for placed in await self.store.bets(round_id) if placed.user_id == user_id]
        return slip_view(round_id, chip, mine, balance, notice)

    async def bet(self, round_id: int, user_id: int, bets: Sequence[Bet]) -> int:
        table = self.table_for(round_id)
        if table is None:
            raise EconomyError("table_gone")
        balance = await self.store.place(round_id, user_id, bets, discord.utils.utcnow())
        table.changed.set()
        return balance

    async def slip_action(self, round_id: int, user_id: int, chip: int, action: str) -> int | None:
        table = self.table_for(round_id)
        if table is None:
            raise EconomyError("table_gone")
        if action in OUTSIDE:
            return await self.bet(round_id, user_id, [outside_bet(action, chip)])
        if action == "undo":
            taken, balance = await self.store.undo(round_id, user_id)
            if taken is None:
                raise EconomyError("undo_empty")
        elif action == "clear":
            refund, balance = await self.store.clear(round_id, user_id)
            if not refund:
                raise EconomyError("undo_empty")
        elif action in ("double", "repeat"):
            if action == "double":
                again = [placed.bet for placed in await self.store.bets(round_id) if placed.user_id == user_id]
            else:
                again = await self.store.last_bets(table.channel_id, user_id, round_id)
            if not again:
                raise EconomyError("double_empty" if action == "double" else "repeat_empty")
            return await self.bet(round_id, user_id, merge(again))
        else:
            return None
        table.changed.set()
        return balance

    async def slip_press(self, interaction: discord.Interaction, round_id: int, chip: int, action: str) -> None:
        if action == "number" and self.table_for(round_id) is not None:
            await interaction.response.send_modal(NumberModal(self, round_id, chip))
            return
        await interaction.response.defer()
        notice, balance = None, None
        try:
            balance = await self.slip_action(round_id, interaction.user.id, chip, action)
        except EconomyError as error:
            notice = refusal_text(error)
        await interaction.edit_original_response(view=await self.slip(round_id, interaction.user.id, chip, notice, balance))

    async def slip_number(self, interaction: discord.Interaction, round_id: int, chip: int, text: str) -> None:
        await interaction.response.defer()
        notice, balance = None, None
        try:
            balance = await self.bet(round_id, interaction.user.id, [pick_bet(text, chip)])
        except EconomyError as error:
            notice = refusal_text(error)
        await interaction.edit_original_response(view=await self.slip(round_id, interaction.user.id, chip, notice, balance))

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        for table in [table for table in self.tables.values() if table.guild_id == guild.id]:
            if table.task is not None:
                table.task.cancel()
            await self.abandon(table)
        await self.store.purge_guild(guild.id)
        _logger.info(f"Purged roulette history for departed guild {guild.id}")

    @tasks.loop(hours=6)
    async def prune(self) -> None:
        removed = await self.store.prune(discord.utils.utcnow() - ROUND_KEEP)
        if removed:
            _logger.info(f"Pruned {removed} old roulette rounds")

    @prune.before_loop
    async def before_prune(self) -> None:
        await self.bot.wait_until_ready()

    @prune.error
    async def prune_error(self, error: BaseException) -> None:
        _logger.error("Roulette prune failed", exc_info=error)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, COMMAND_COOLDOWN, commands.BucketType.user)
    async def roulette(self, ctx: GuildContext) -> None:
        """Opens a Spork Royale roulette table in this channel"""
        problem = self.cannot_open(ctx.channel.id, ctx.bot_permissions)
        if problem is not None:
            await ctx.send(refusal(problem), ephemeral=True)
            return
        await ctx.defer()
        async with self._opening:
            problem = self.cannot_open(ctx.channel.id, ctx.bot_permissions)
            if problem is not None:
                await ctx.send(refusal(problem))
                return
            table = await self.open_table(ctx.guild.id, ctx.channel.id, ctx.author.id)
        try:
            view, files = await self.betting_card(table)
            message = await ctx.send(view=view, files=files, allowed_mentions=QUIET)
            await self.start(table, message.id)
        except Exception:
            await self.abandon(table)
            raise


async def setup(bot: SporkBot) -> None:
    await bot.add_cog(Roulette(bot))
