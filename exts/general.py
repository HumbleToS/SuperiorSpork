from __future__ import annotations

import datetime
import importlib.metadata
import logging
import math
import os
import platform
import re
import time
from typing import TYPE_CHECKING, Any, cast

import discord
import psutil
from discord import app_commands, ui
from discord.ext import commands
from discord.ext.commands.hybrid import HybridAppCommand

import config
from config import PREFIX

from .utils.cache import TTLCache
from .utils.checks import is_guild_owner
from .utils.embeds import SporkEmbed, pastel_color
from .utils.emojis import Status
from .utils.guilds import GuildGraphics
from .utils.layouts import SporkLayout, graphics_gallery
from .utils.stats import rank_for
from .utils.time import how_long, how_old, ts
from .utils.wording import meter, plural

if TYPE_CHECKING:
    from discord.ext.commands import Context

    from bot import Spork

    from .stats import Stats
    from .utils.context import GuildContext

_logger = logging.getLogger(__name__)

ABOUT_TIMEOUT = 300.0  # the refresh button goes dark five minutes after the card is sent
REFRESH_COOLDOWN = 60.0  # per user, across every about card
DEGRADED_MS = 300  # websocket or api round-trip above this, or cpu above the percent, reads as degraded
DEGRADED_CPU = 80.0
UNHEALTHY_MS = 1000
UNHEALTHY_CPU = 95.0
METER_MS = 500  # a full latency bar
STATUS_PAGE = "Status"  # the page the card opens on

DEPENDENCIES: tuple[tuple[str, str], ...] = (
    ("discord.py", "gateway, app commands, Components V2"),
    ("asyncpg", "Postgres driver, one pool for the process"),
    ("aiohttp", "one shared session, plus the internal API server"),
    ("discord-ext-voice-recv", "voice receive for recordings"),
    ("PyNaCl", "voice encryption"),
    ("faster-whisper", "local transcription on CTranslate2"),
    ("Pillow", "activity charts"),
    ("psutil", "the host numbers on this card"),
    ("jishaku", "owner debugging"),
)

# profile badges by public flag, in the order the Discord profile shows them;
# internal flags (spammer, team_user) stay out
BADGES: dict[str, str] = {
    "staff": "Discord Staff",
    "partner": "Partnered Server Owner",
    "hypesquad": "HypeSquad Events",
    "bug_hunter": "Discord Bug Hunter",
    "bug_hunter_level_2": "Discord Bug Hunter Gold",
    "hypesquad_bravery": "HypeSquad Bravery",
    "hypesquad_brilliance": "HypeSquad Brilliance",
    "hypesquad_balance": "HypeSquad Balance",
    "early_supporter": "Early Supporter",
    "early_verified_bot_developer": "Early Verified Bot Developer",
    "discord_certified_moderator": "Moderator Programs Alumni",
    "active_developer": "Active Developer",
    "verified_bot": "Verified Bot",
    "bot_http_interactions": "Supports Commands",
    "system": "System",
}


def badges(flags: discord.PublicUserFlags) -> list[str]:
    """The badge names a user's public flags earn, in profile order."""
    return [name for flag, name in BADGES.items() if getattr(flags, flag)]


def dependency_lines() -> str:
    lines = []
    for name, purpose in DEPENDENCIES:
        try:
            installed = f"`{importlib.metadata.version(name).partition('+')[0]}`"  # no git local segment
        except importlib.metadata.PackageNotFoundError:
            installed = "`missing`"
        lines.append(f"**{name}** {installed} — {purpose}")
    return "\n".join(lines)


def registered_commands(bot: commands.Bot) -> int:
    """How many commands are listable, counted the way help lists them: leaves only, nothing hidden."""
    prefix = sum(
        1
        for command in bot.walk_commands()
        if not (command.hidden or any(parent.hidden for parent in command.parents))
        and not (isinstance(command, commands.Group) and command.commands)
    )
    slash_only = sum(
        1
        for command in bot.tree.walk_commands()
        if isinstance(command, app_commands.Command)
        and not isinstance(command, HybridAppCommand)
        and not (command.root_parent or command).extras.get("hidden")
    )
    return prefix + slash_only


class AboutReading:
    """One look at the bot: the header line, the colour its health earns, and every page's text."""

    def __init__(self, header: str, footer: str, colour: discord.Colour, pages: dict[str, list[str]]) -> None:
        self.header = header
        self.footer = footer
        self.colour = colour
        self.pages = pages


class PageButton(ui.Button["AboutView"]):
    def __init__(self, page: str, *, current: bool) -> None:
        style = discord.ButtonStyle.primary if current else discord.ButtonStyle.secondary
        super().__init__(label=page, style=style, disabled=current)
        self.page = page

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if view is not None:
            view.page = self.page
            view.render()
            await interaction.response.edit_message(view=view)


class RefreshButton(ui.Button["AboutView"]):
    def __init__(self) -> None:
        super().__init__(label="Refresh", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if view is None:
            return
        retry_after = view.cog.refresh_cooldown.update_rate_limit(interaction)
        if retry_after:
            await interaction.response.send_message(
                f"Give it `{math.ceil(retry_after)}s` before refreshing again.", ephemeral=True
            )
            return
        await interaction.response.defer()
        await view.refresh()
        await interaction.edit_original_response(view=view)


class AboutView(SporkLayout):
    """The about card: a page per section, anyone can flip or refresh it, and it goes dark after five minutes."""

    def __init__(self, cog: General, channel: discord.abc.Messageable, reading: AboutReading) -> None:
        super().__init__(timeout=ABOUT_TIMEOUT)
        self.cog = cog
        self.channel = channel
        self.reading = reading
        self.page = STATUS_PAGE
        self.expires_at = time.monotonic() + ABOUT_TIMEOUT
        self.message: discord.Message | None = None
        self.render()

    def render(self) -> None:
        reading = self.reading
        self.accent_colour = reading.colour
        items: list[ui.Item[Any]] = [
            ui.Section(reading.header, accessory=ui.Thumbnail(self.cog.bot.user.display_avatar.url)),
            ui.Separator(spacing=discord.SeparatorSpacing.large),
            *(ui.TextDisplay(text) for text in reading.pages[self.page]),
            ui.Separator(),
            ui.TextDisplay(reading.footer),
            ui.ActionRow(*(PageButton(page, current=page == self.page) for page in reading.pages)),
            ui.ActionRow(RefreshButton()),
        ]
        self.replace(*items)

    async def refresh(self) -> None:
        self.reading = await self.cog.about_reading(self.channel)
        self.render()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # a press normally restarts the view's clock; keep the five minutes counting from the first send
        self.timeout = max(self.expires_at - time.monotonic(), 0.1)
        return True

    async def on_timeout(self) -> None:
        for item in self.walk_children():
            if isinstance(item, ui.Button):
                item.disabled = True
        try:
            if self.message is not None:
                await self.message.edit(view=self)
        except discord.HTTPException:
            pass  # the message is gone; nothing left to disable


class General(commands.Cog, description="Server, user, and bot info"):
    def __init__(self, bot: Spork) -> None:
        self.bot = bot
        self._current_process = psutil.Process(os.getpid())
        self._current_process.cpu_percent()  # the first reading is always 0.0, prime it
        psutil.cpu_percent()  # same for the host-wide reading
        self._profile_cache = TTLCache(ttl=900)  # banners/accents barely change; 15 minutes spares the API
        self.commands_run = 0
        self.dependency_lines = dependency_lines()  # read once: installed versions never change while the process lives
        self.refresh_cooldown: commands.CooldownMapping[discord.Interaction] = commands.CooldownMapping.from_cooldown(
            1, REFRESH_COOLDOWN, lambda interaction: interaction.user.id
        )

    @commands.Cog.listener(name="on_command_completion")
    async def count_command(self, ctx: Context) -> None:
        self.commands_run += 1

    @commands.Cog.listener(name="on_app_command_completion")
    async def count_app_command(
        self, interaction: discord.Interaction, command: app_commands.Command[Any, ..., Any] | app_commands.ContextMenu
    ) -> None:
        # hybrids already arrived through on_command_completion
        if not isinstance(command, HybridAppCommand):
            self.commands_run += 1

    @commands.Cog.listener(name="on_message")
    async def mention_responder(self, message: discord.Message) -> discord.Message | None:
        guild = message.guild
        if not guild:
            return
        if re.fullmatch(rf"<@!?{guild.me.id}>", message.content):
            prefix = await self.bot.settings.get_prefix(guild.id) or PREFIX
            embed = SporkEmbed(
                description=f"Hello! My prefix is `{prefix}`",
            )
            return await message.reply(embed=embed)
        return

    @commands.hybrid_command()
    @commands.guild_only()
    @is_guild_owner()
    @app_commands.describe(new_prefix="The new prefix, leave empty to see the current one")
    async def prefix(self, ctx: GuildContext, new_prefix: str | None = None) -> None:
        """Shows or changes my prefix for this server

        Parameters
        ----------
        new_prefix : str | None, optional
            The new prefix, leave empty to see the current one
        """
        if new_prefix is None:
            current = await self.bot.settings.get_prefix(ctx.guild.id) or PREFIX
            await ctx.send(f"My prefix here is `{current}`")
            return

        if len(new_prefix) > 10:
            await ctx.send("That prefix is too long! Keep it to 10 characters or less.")
            return

        await self.bot.settings.set_prefix(ctx.guild.id, new_prefix)
        await ctx.send(f"My prefix here is now `{new_prefix}`")

    @commands.command(aliases=("cu", "pb"))
    @commands.guild_only()
    @commands.cooldown(1, 5.0, commands.BucketType.user)
    async def cleanup(self, ctx: GuildContext, amount: int = 100) -> None:
        """Purges messages from and relating to the bot.

        Parameters
        ----------
        amount : int, optional
            The number of messages to check (1-100), defaults to 100.
        """
        amount = max(min(amount, 100), 1) if not await self.bot.is_owner(ctx.author) else max(min(amount, 1000), 1)

        a = ctx.author
        c = ctx.channel

        _logger.debug(f"Processing cleanup command from {a.id=} {c.id=} {amount=}")

        async with ctx.typing():
            bulk = ctx.channel.permissions_for(ctx.guild.me).manage_messages
            try:
                channel_prefixes = tuple(await self.bot.get_prefix(ctx.message))
                msgs = await ctx.channel.purge(
                    bulk=bulk,
                    limit=amount,
                    check=lambda m: m.author == self.bot.user or (bulk and m.content.startswith(channel_prefixes)),
                )
                await ctx.send(f"Removed {len(msgs)} messages.", delete_after=2.0)

            except (discord.Forbidden, discord.HTTPException):
                await ctx.send("I couldn't process this request. Please check my permissions.")

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, 5.0, commands.BucketType.user)
    @app_commands.describe(user="A user or guild member, defaults to you")
    async def whois(self, ctx: GuildContext, *, user: discord.Member | discord.User | None = None) -> None:
        """Shows info about a user

        Parameters
        ----------
        user : discord.Member | discord.User | None, optional
            A user or guild member, by default None
        """
        user = user or ctx.author
        await ctx.defer()
        # banner and accent colour only come on a fetch
        fetched = self._profile_cache.get(user.id)
        if fetched is None:
            fetched = await self.bot.fetch_user(user.id)
            self._profile_cache.set(user.id, fetched)
        # Roles and format_date credit: https://github.com/Rapptz/RoboDanny
        roles = [role.name.replace("@", "@\u200b") for role in getattr(user, "roles", [])[:0:-1]]  # top first, no @everyone

        def format_date(datetime: datetime.datetime | None) -> str:
            if datetime is None:
                return "N/A"
            return f"{ts(datetime):F}\n╰ {ts(datetime):R}"

        # names render markdown inside a TextDisplay, so escape them
        display_name = discord.utils.escape_markdown(user.display_name)
        username = discord.utils.escape_markdown(str(user))
        if isinstance(user, discord.Member):
            try:
                status = Status[str(user.status)].value
            except KeyError:
                status = Status.offline.value
            title = f"# {display_name}\n{status} {username}"
        else:
            title = f"# {display_name}" if display_name == username else f"# {display_name}\n{username}"

        items: list[ui.Item] = [
            ui.Section(title, accessory=ui.Thumbnail(user.display_avatar.url)),
            ui.Separator(spacing=discord.SeparatorSpacing.large),
        ]

        if isinstance(user, discord.Member):
            spotify = discord.utils.find(lambda activities: isinstance(activities, discord.Spotify), user.activities)
            if isinstance(spotify, discord.Spotify):
                artists = ", ".join(spotify.artists)
                items.append(
                    ui.TextDisplay(
                        f"### Spotify"
                        f"\nListening to [**{spotify.title}** by **{artists}**]({spotify.track_url}) on **{spotify.album}**"
                    )
                )

        items.append(ui.TextDisplay(f"### Joined\n{format_date(getattr(user, 'joined_at', None))}"))
        items.append(ui.TextDisplay(f"### Registered\n{format_date(user.created_at)}"))
        if isinstance(user, discord.Member) and user.premium_since is not None:
            items.append(ui.TextDisplay(f"### Boosting Since\n{format_date(user.premium_since)}"))

        earned = badges(user.public_flags)
        if earned:
            items.append(ui.TextDisplay(f"### Badges\n{', '.join(earned)}"))

        stats = self.bot.get_cog("Stats")
        if isinstance(user, discord.Member) and not user.bot and stats is not None:
            total = await cast("Stats", stats).lifetime_messages(ctx.guild, user.id)
            if total is not None:
                rank = rank_for(total)
                if rank.next_name is not None and rank.next_floor is not None:
                    climb = f"╰ `{rank.next_floor - total:,}` more to {rank.next_name}"
                else:
                    climb = "╰ top of the ladder"
                items.append(ui.TextDisplay(f"### Rank\n**{rank.name}** · `{total:,}` messages here\n{climb}"))

        if roles:
            items.append(ui.TextDisplay(f"### Roles\n{', '.join(roles) if len(roles) < 15 else f'{len(roles)} roles'}"))

        items.append(ui.TextDisplay(f"### Mutual Servers\nYou are in `{len(user.mutual_guilds):,}` servers with the bot!"))

        gallery = graphics_gallery(fetched.banner)
        if gallery:
            items.append(gallery)

        items.append(ui.Separator())
        items.append(ui.TextDisplay(f"-# User ID: {user.id}"))
        await ctx.send(view=SporkLayout(*items, accent_colour=fetched.accent_colour or pastel_color(user.id)))

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.cooldown(1, 5.0, commands.BucketType.user)
    async def serverinfo(self, ctx: GuildContext) -> None:
        """Show general info about the server"""
        guild = ctx.guild
        guild_age = how_old(discord.utils.utcnow() - guild.created_at)
        member_count = guild.member_count or len(guild.members)

        # Last boost, status info, role count inspired by:
        # https://github.com/DuckBot-Discord/DuckBot
        last_boost = max(guild.members, key=lambda m: m.premium_since or guild.created_at)
        if last_boost.premium_since is not None:
            boost = f"\n{last_boost}\n╰ {ts(last_boost.premium_since):R}"
        else:
            boost = "No active boosters"

        # one pass over the member list instead of five; big guilds notice
        bots = online_count = idle_count = dnd_count = offline_count = 0
        for member in guild.members:
            bots += member.bot
            if member.status is discord.Status.online:
                online_count += 1
            elif member.status is discord.Status.idle:
                idle_count += 1
            elif member.status is discord.Status.dnd:
                dnd_count += 1
            elif member.status is discord.Status.offline:
                offline_count += 1

        title = f"# {discord.utils.escape_markdown(guild.name)}\n{plural(member_count):member} are in this server!"
        header = ui.Section(title, accessory=ui.Thumbnail(guild.icon.url)) if guild.icon else ui.TextDisplay(title)

        items: list[ui.Item] = [
            header,
            ui.Separator(spacing=discord.SeparatorSpacing.large),
            ui.TextDisplay(
                f"### Info"
                f"\n**Owner:** {guild.owner}"
                f"\n**Role Count:** {len(guild.roles):,}"
                f"\n**File Size Limit:** {guild.filesize_limit // 1048576:,} MB"
            ),
            ui.TextDisplay(
                f"### Boosts"
                f"\n**Level:** {guild.premium_tier} | {plural(guild.premium_subscription_count):Boost}"
                f"\n**Booster Count:** {len(guild.premium_subscribers):,}"
                f"\n**Last Booster:** {boost}"
            ),
            ui.TextDisplay(
                f"### Members"
                f"\n**Total:** {plural(member_count):member} ({plural(bots):bot})"
                f"\n**Member Limit:** {f'{guild.max_members:,}' if guild.max_members else 'N/A'}"
            ),
            ui.TextDisplay(
                f"### Status Counts"
                f"\n{Status.online.value} Online: {online_count:,}"
                f"\n{Status.idle.value} Idle: {idle_count:,}"
                f"\n{Status.dnd.value} DND: {dnd_count:,}"
                f"\n{Status.offline.value} Offline: {offline_count:,}"
            ),
        ]

        graphics = GuildGraphics.from_guild(guild)
        gallery = graphics_gallery(graphics.banner, graphics.splash)
        if gallery:
            items.append(gallery)

        items.append(ui.Separator())
        items.append(ui.TextDisplay(f"-# The server is {guild_age} • Guild ID: {guild.id}"))
        await ctx.send(view=SporkLayout(*items, accent_colour=pastel_color(guild.id)))

    @commands.hybrid_command()
    @commands.cooldown(1, 5.0, commands.BucketType.user)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(invite_code="A guilds invite or vanity")
    async def inviteinfo(self, ctx: Context, invite_code: str) -> discord.Message | None:
        """Get information about a guilds invite

        Parameters
        ----------
        invite_code : str
            A guilds invite or vanity
        """
        await ctx.defer()
        try:
            invite = await self.bot.fetch_invite(invite_code, with_counts=True)
        except discord.NotFound:
            return await ctx.send("Could not get information about that invite.")

        if invite.inviter:
            user_info = (
                f"Name and ID: {invite.inviter} `({invite.inviter.id})`\n╰ Registered on {ts(invite.inviter.created_at):F}"
            )
        else:
            user_info = "I could not fetch any user information, this could be due to a vanity invite."

        items: list[ui.Item] = []
        accent = None

        if isinstance(invite.guild, (discord.PartialInviteGuild, discord.Guild)):
            guild_age = how_old(discord.utils.utcnow() - invite.guild.created_at)

            title = (
                f"# Invite Information"
                f"\nInvite information about [{invite.code}]({invite.url})"
                f"{f' (the vanity is {invite.guild.vanity_url_code})' if invite.guild.vanity_url_code else ''}"
                f" and has been used `{f'{invite.uses:,}' if invite.uses is not None else '0'}` times."
            )
            header = (
                ui.Section(title, accessory=ui.Thumbnail(invite.guild.icon.url))
                if invite.guild.icon
                else ui.TextDisplay(title)
            )
            items.extend((header, ui.Separator(spacing=discord.SeparatorSpacing.large)))

            guild_name = discord.utils.escape_markdown(invite.guild.name)
            accent = pastel_color(invite.guild.id)
            items.append(ui.TextDisplay(f"### User Information\n{user_info}"))

            if isinstance(invite.expires_at, datetime.datetime):
                items.append(
                    ui.TextDisplay(f"### The Invites Demise\n{ts(invite.expires_at):F}\n╰ {ts(invite.expires_at):R}")
                )

            items.append(
                ui.TextDisplay(
                    f"### {guild_name} Description"
                    f"\n{invite.guild.description if invite.guild.description else 'No guild description found.'}"
                )
            )

            items.append(ui.TextDisplay(f"### Guild Created On\n{ts(invite.guild.created_at):F}\n╰ That's {guild_age}!"))
            items.append(ui.TextDisplay(f"### Verification Level\n{f'{invite.guild.verification_level!s}'.capitalize()}"))

            if isinstance(invite.channel, (discord.PartialInviteChannel, discord.abc.GuildChannel)):
                items.append(
                    ui.TextDisplay(
                        f"### Invite Channel"
                        f"\n[#{invite.channel}](https://discord.com/channels/{invite.guild.id}/{invite.channel.id})"
                        f" `({invite.channel.id})`"
                        f"\n╰ Created on {ts(invite.channel.created_at):F}"
                    )
                )

            boost_count = invite.guild.premium_subscription_count
            items.append(
                ui.TextDisplay(
                    f"### Member Counts"
                    f"\nUsers Online: `{invite.approximate_presence_count:,}`"
                    f"\nMember Count: `{invite.approximate_member_count:,}`"
                    f"\nBooster Count: `{f'{boost_count:,}' if boost_count != 0 else ':('}`"
                )
            )

            graphics = GuildGraphics.from_guild(invite.guild)
            gallery = graphics_gallery(graphics.banner, graphics.splash)
            if gallery:
                items.append(gallery)

            items.extend((ui.Separator(), ui.TextDisplay(f"-# {guild_name} | {invite.guild.id}")))
        else:
            items.append(ui.TextDisplay(f"# Invite Information\n### User Information\n{user_info}"))

        await ctx.send(view=SporkLayout(*items, accent_colour=accent))

    @commands.hybrid_command()
    async def privacy(self, ctx: Context) -> None:
        """What data I collect, how long it's kept, and how to delete your data"""
        privacy_url = getattr(config, "PRIVACY_URL", "")
        terms_url = getattr(config, "TERMS_URL", "")
        support_url = getattr(config, "SUPPORT_URL", "")
        items: list[ui.Item] = [
            ui.TextDisplay("# Privacy"),
            ui.Separator(spacing=discord.SeparatorSpacing.large),
            ui.TextDisplay(
                "### What gets collected"
                "\nVoice audio is captured only during sessions someone explicitly starts with `record start`,"
                " announced in chat, and only from users who acknowledged inclusion. Raw audio is deleted the"
                " moment transcription finishes; the transcript and an AI recap are kept for the server's"
                " retention window (90 days unless changed). In servers that turn on anti-brainrot, messages in"
                " the opted-in channels are checked against a wordlist; only heat numbers and counters are stored,"
                " never the text. Every server also gets activity counts — messages, joins, leaves, and commands per"
                " day, by channel and by member — as numbers only, never text, kept until the server turns them off"
                " with `stats off`. `whois` shows a member's lifetime message count and rank: one baseline from"
                " Discord's own search index, kept up to date from those counts. The developer can see the counts,"
                " along with server and member metadata, for support and debugging, and every such look is logged."
                " Beyond that: per-server settings and prefixes."
            ),
            ui.TextDisplay(
                "### How to delete"
                "\n`optout` permanently excludes your audio in a server, `recap delete` removes a whole session,"
                " `stats off` (Manage Server) stops activity counts and deletes them, `report` asks for your own"
                " counts to be deleted, and removing me from a server purges everything I stored for it."
            ),
            ui.TextDisplay(f"[Privacy Policy]({privacy_url}) • [Terms of Service]({terms_url})"),
            ui.Separator(),
            ui.TextDisplay(
                f"-# Something wrong? `report` reaches the owner, or ask in the [support server]({support_url})."
                if support_url
                else "-# Something wrong? `report` reaches the owner."
            ),
        ]
        await ctx.send(view=SporkLayout(*items))

    @commands.hybrid_command()
    @commands.cooldown(1, 60.0, commands.BucketType.user)
    @app_commands.describe(message="What went wrong, or what the owner should know")
    async def report(self, ctx: Context, *, message: str) -> None:
        """Files a report to the bot owner

        Parameters
        ----------
        message : str
            What went wrong, or what the owner should know
        """
        destination = self.bot.get_channel(getattr(config, "REPORT_CHANNEL_ID", 0))
        if destination is None:
            destination = (await self.bot.application_info()).owner
        embed = SporkEmbed(title="Report", description=message[:2000])
        embed.set_footer(text=f"From {ctx.author} ({ctx.author.id}) in {ctx.guild or 'DMs'}")
        try:
            await destination.send(embed=embed)
        except discord.HTTPException:
            await ctx.send("I couldn't deliver that report — please try again later.")
            return
        _logger.info(f"Report filed by {ctx.author.id}")
        await ctx.send("Thanks — your report is with the owner.", ephemeral=True)

    async def api_latency(self, channel: discord.abc.Messageable) -> float:
        before = time.perf_counter()
        await channel.typing()
        return (time.perf_counter() - before) * 1000

    def health(self, api_latency: float, websocket_latency: float, cpu: float) -> tuple[str, discord.Colour]:
        slowest = max(api_latency, websocket_latency)
        if not math.isfinite(websocket_latency) or slowest > UNHEALTHY_MS or cpu > UNHEALTHY_CPU:
            return f"{Status.dnd.value} Unhealthy", discord.Colour.red()
        if slowest > DEGRADED_MS or cpu > DEGRADED_CPU:
            return f"{Status.idle.value} Degraded", discord.Colour.yellow()
        return f"{Status.online.value} Healthy", discord.Colour.green()

    async def postgres_version(self) -> str:
        # the server's own number, from a pooled connection's handshake; no query
        async with self.bot.pool.acquire() as connection:
            major, minor, micro, *_ = connection.get_server_version()
        return f"{major}.{minor}" if major >= 10 else f"{major}.{minor}.{micro}"

    async def about_reading(self, channel: discord.abc.Messageable) -> AboutReading:
        api_latency = await self.api_latency(channel)
        postgres = await self.postgres_version()
        started = self.bot.start_time
        websocket_latency = self.bot.latency * 1000
        cpu = psutil.cpu_percent()
        memory = psutil.virtual_memory()
        resident = self._current_process.memory_info().rss
        status, colour = self.health(api_latency, websocket_latency, cpu)
        websocket = f"`{websocket_latency:,.0f}ms`" if math.isfinite(websocket_latency) else "`n/a`"
        shards = f"\n**Shards:** `{self.bot.shard_count:,}`" if self.bot.shard_count else ""
        recap_model = getattr(config, "RECAP_MODEL", "claude-haiku-4-5-20251001")
        whisper_model = getattr(config, "WHISPER_MODEL", "small")
        links = [
            f"[{label}]({url})"
            for label, url in (
                ("Support Server", getattr(config, "SUPPORT_URL", "")),
                ("Dashboard", getattr(config, "DASHBOARD_URL", "")),
                ("Privacy Policy", getattr(config, "PRIVACY_URL", "")),
                ("Terms of Service", getattr(config, "TERMS_URL", "")),
            )
            if url
        ]
        status_page = [
            f"### Bot"
            f"\n**Servers:** `{len(self.bot.guilds):,}`"
            f"\n**Users:** `{len(self.bot.users):,}`"
            f"{shards}"
            f"\n**Commands:** `{registered_commands(self.bot):,}` registered"
            f"\n**Commands run:** `{self.commands_run:,}` this session",
            f"### Host"
            f"\n**CPU:** {meter(cpu, 100)} `{cpu:.0f}%`"
            f"\n**RAM:** {meter(memory.used, memory.total)} `{memory.used / 2**30:.1f} / {memory.total / 2**30:.1f} GiB`"
            f" · `{resident / 2**20:,.0f} MiB` of it is mine"
            f"\n**Threads:** `{self._current_process.num_threads():,}`"
            f"\n**Python:** `{platform.python_version()}`"
            f"\n**OS:** `{platform.system()} {platform.release()}`",
            f"### Latency"
            f"\n**Websocket:** {meter(websocket_latency, METER_MS)} {websocket}"
            f"\n**API:** {meter(api_latency, METER_MS)} `{api_latency:,.0f}ms`",
        ]
        if links:
            status_page.append(f"### Links\n{' • '.join(links)}")
        pages = {
            STATUS_PAGE: status_page,
            "What it is": [
                "### What it is"
                f"\nA single-process discord.py gateway bot on Python {platform.python_version()}. One asyncio loop"
                " runs the gateway connection, every cog, the task loops, and an aiohttp server that the dashboard"
                " calls over a private Docker network. All state lives in Postgres through one asyncpg pool; the"
                " only files on disk are logs and whisper models. Commands are hybrids: the same callback answers"
                " a slash command and a prefix command."
            ],
            "Modules": [
                "### Modules"
                "\n**Info cards** — `whois`, `serverinfo`, `inviteinfo`, built as Components V2 layouts"
                f"\n**Voice recaps** — consent-gated capture → local whisper (`{whisper_model}`) → one"
                f" `{recap_model}` call → a searchable per-server journal, metered by recorded minutes"
                "\n**Anti-brainrot** — wordlist heat with decay, escalating warnings, timeouts; numbers only, never text"
                "\n**Activity counts** — messages, joins, leaves, and commands per day, counted from events, flushed in"
                " one batched transaction; no message is ever read"
                "\n**Help** — built from the command registry on every call, lists only what you can run"
                "\n**Developer tools** — the `/dev` group: server and user insights, charts, an audit log"
                "\n**Internal API** — bearer-token aiohttp routes the dashboard uses; never published, never routed"
            ],
            "Dependencies": [f"### Dependencies\n{self.dependency_lines}"],
            "Runtime": [
                "### Runtime"
                "\n**Image:** `python:3.13-slim`, multi-stage, non-root (UID 10001), `ffmpeg` and `libopus` for voice"
                f"\n**Database:** PostgreSQL `{postgres}` in a sidecar container, schema applied at startup"
                "\n**Dashboard:** Next.js in its own container behind Traefik; it has no database of its own"
                "\n**Config:** one `config.py` bind-mounted read-only; no `.env`, no secrets in the image"
                "\n**Shutdown:** SIGTERM is handled, so `docker stop` closes the gateway session cleanly"
            ],
        }
        return AboutReading(
            header=(
                f"# About Superior Spork"
                f"\n{status} · running for `{how_long(discord.utils.utcnow() - started)}`, started {ts(started):R}"
            ),
            footer=(
                f"-# Made in discord.py {discord.__version__} on Python {platform.python_version()}"
                f" • Running since {ts(started):F}"
            ),
            colour=colour,
            pages=pages,
        )

    @commands.hybrid_command()
    @commands.cooldown(1, 5.0, commands.BucketType.user)
    async def about(self, ctx: Context) -> None:
        """Shows info about the bot"""
        await ctx.defer()
        view = AboutView(self, ctx.channel, await self.about_reading(ctx.channel))
        view.message = await ctx.send(view=view)


async def setup(bot: Spork) -> None:
    await bot.add_cog(General(bot))
