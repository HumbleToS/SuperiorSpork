import { z } from "zod";

/**
 * The bot's internal API contract (docs/internal-api.md in the bot repo), as zod schemas. Every
 * response the dashboard reads is parsed through these, and every TypeScript type comes from them.
 * Unknown fields are stripped, not rejected, so the bot can add fields without breaking us.
 */

export const Snowflake = z.string().regex(/^\d{1,20}$/, "not a Discord id");
export type Snowflake = z.infer<typeof Snowflake>;

const Iso = z.iso.datetime({ offset: true });
const Hex = z.string().regex(/^#[0-9a-f]{6}$/i);

export const ApiErrorBody = z.object({
  code: z.string(),
  message: z.string(),
  field: z.string().optional(),
  problems: z.array(z.string()).optional(),
});
export type ApiErrorBody = z.infer<typeof ApiErrorBody>;

export const PageMeta = z.object({
  page: z.number().int().min(1),
  per_page: z.number().int().min(1),
  total: z.number().int().min(0),
  pages: z.number().int().min(1),
});
export type PageMeta = z.infer<typeof PageMeta>;

export const Failure = z.object({ ok: z.literal(false), error: ApiErrorBody, data: z.unknown().optional() });

export function success<T extends z.ZodType>(data: T) {
  return z.object({ ok: z.literal(true), data });
}

export function paged<T extends z.ZodType>(item: T) {
  return z.object({ ok: z.literal(true), data: z.array(item), page: PageMeta });
}

// the process

export const Health = z.object({ ready: z.boolean(), latency_ms: z.number(), guilds: z.number().int() });
export type Health = z.infer<typeof Health>;

export const AppInfo = z.object({
  application_id: Snowflake,
  permissions: z.string().regex(/^\d+$/),
  invite_url: z.url(),
  prefix: z.string(),
});
export type AppInfo = z.infer<typeof AppInfo>;

// commands

export const Command = z.object({
  name: z.string(),
  shown_name: z.string(),
  description: z.string(),
  details: z.string(),
  usage: z.string(),
  example: z.string(),
  permissions: z.array(z.string()),
  guild_only: z.boolean(),
  cooldown: z.string().nullable(),
  slash: z.boolean(),
  slash_id: Snowflake.nullable(),
});
export type Command = z.infer<typeof Command>;

export const CommandCategory = z.object({
  name: z.string(),
  blurb: z.string(),
  emoji: z.string().nullable(),
  commands: z.array(Command),
});
export type CommandCategory = z.infer<typeof CommandCategory>;

export const CommandsIndex = z.object({ prefix: z.string(), categories: z.array(CommandCategory) });
export type CommandsIndex = z.infer<typeof CommandsIndex>;

// anti-brainrot constants

export const BrainrotDefaults = z.object({
  default_terms: z.array(z.string()),
  tiers: z.array(z.object({ min_offenses: z.number().int(), title: z.string() })),
  max_heat: z.number().int(),
  decay_seconds: z.number().int(),
  window_seconds: z.number().int(),
  window_cap: z.number().int(),
  spam_hits: z.number().int(),
  repeat_days: z.number().int(),
  mute_modes: z.array(z.enum(["timeout", "role"])),
  limits: z.object({
    channels: z.number().int(),
    custom_terms: z.number().int(),
    exemptions: z.number().int(),
    term_length: z.object({ min: z.number().int(), max: z.number().int() }),
    ladder_steps: z.number().int(),
    mute_seconds: z.object({ min: z.number().int(), max: z.number().int() }),
    warn_delete_seconds: z.object({ min: z.number().int(), max: z.number().int() }),
    max_timeout_seconds: z.number().int(),
  }),
});
export type BrainrotDefaults = z.infer<typeof BrainrotDefaults>;

// guilds

export const GuildSummary = z.object({
  id: Snowflake,
  name: z.string(),
  icon: z.url().nullable(),
  accent: Hex,
  owner: z.boolean(),
});
export type GuildSummary = z.infer<typeof GuildSummary>;

export const ChannelType = z.enum(["text", "announcement", "voice", "stage", "forum", "media", "thread"]);
export type ChannelType = z.infer<typeof ChannelType>;

export const Channel = z.object({
  id: Snowflake,
  name: z.string(),
  type: ChannelType.nullable(),
  position: z.number().int(),
  category: z.object({ id: Snowflake, name: z.string() }).nullable(),
});
export type Channel = z.infer<typeof Channel>;

export const Role = z.object({
  id: Snowflake,
  name: z.string(),
  color: Hex.nullable(),
  position: z.number().int(),
  managed: z.boolean(),
  everyone: z.boolean(),
  assignable: z.boolean(),
});
export type Role = z.infer<typeof Role>;

export const BotPermissions = z.object({
  view_channel: z.boolean(),
  send_messages: z.boolean(),
  embed_links: z.boolean(),
  manage_messages: z.boolean(),
  moderate_members: z.boolean(),
  manage_roles: z.boolean(),
  read_message_history: z.boolean(),
});
export type BotPermissions = z.infer<typeof BotPermissions>;

export const Readiness = z.object({ ready: z.boolean(), problems: z.array(z.string()) });
export type Readiness = z.infer<typeof Readiness>;

export const GuildMeta = z.object({
  id: Snowflake,
  name: z.string(),
  icon: z.url().nullable(),
  accent: Hex,
  owner_id: Snowflake,
  channels: z.array(Channel),
  roles: z.array(Role),
  me: z.object({ top_role_id: Snowflake, permissions: BotPermissions }),
  brainrot: Readiness,
});
export type GuildMeta = z.infer<typeof GuildMeta>;

export const MemberRef = z.object({
  id: Snowflake,
  name: z.string().nullable(),
  username: z.string().nullable(),
  avatar: z.url().nullable(),
  bot: z.boolean(),
});
export type MemberRef = z.infer<typeof MemberRef>;

// anti-brainrot config and lists

export const MuteMode = z.enum(["timeout", "role"]);
export type MuteMode = z.infer<typeof MuteMode>;

export const BrainrotConfig = z.object({
  enabled: z.boolean(),
  mute_mode: MuteMode,
  mute_role_id: Snowflake.nullable(),
  mute_seconds: z.number().int(),
  ladder_seconds: z.array(z.number().int()),
  warn_delete_seconds: z.number().int(),
  delete_messages: z.boolean(),
  include_mods: z.boolean(),
  modlog_channel_id: Snowflake.nullable(),
  ready: z.boolean(),
  problems: z.array(z.string()),
  counts: z.object({
    channels: z.number().int(),
    terms: z.number().int(),
    added: z.number().int(),
    removed: z.number().int(),
    allowed: z.number().int(),
    exempt_roles: z.number().int(),
    exempt_users: z.number().int(),
  }),
});
export type BrainrotConfig = z.infer<typeof BrainrotConfig>;

/** What PATCH /config accepts: any subset. Validated here before it ever leaves the server. */
export const BrainrotConfigPatch = z
  .object({
    enabled: z.boolean(),
    mute_mode: MuteMode,
    mute_role_id: Snowflake.nullable(),
    mute_seconds: z.number().int().min(60).max(2_419_200),
    ladder_seconds: z.array(z.number().int().min(60).max(2_419_200)).min(1).max(5),
    warn_delete_seconds: z.number().int().min(0).max(600),
    delete_messages: z.boolean(),
    include_mods: z.boolean(),
    modlog_channel_id: Snowflake.nullable(),
  })
  .partial();
export type BrainrotConfigPatch = z.infer<typeof BrainrotConfigPatch>;

export const WatchedChannel = z.object({
  id: Snowflake,
  name: z.string().nullable(),
  type: ChannelType.nullable(),
  exists: z.boolean(),
});
export type WatchedChannel = z.infer<typeof WatchedChannel>;

export const ChannelsList = z.object({ channels: z.array(WatchedChannel) });
export type ChannelsList = z.infer<typeof ChannelsList>;

export const TermsLists = z.object({
  active: z.array(z.string()),
  defaults: z.array(z.string()),
  added: z.array(z.string()),
  removed: z.array(z.string()),
  allowed: z.array(z.string()),
});
export type TermsLists = z.infer<typeof TermsLists>;

export const Allowlist = z.object({ allowed: z.array(z.string()) });
export type Allowlist = z.infer<typeof Allowlist>;

export const Exemptions = z.object({
  roles: z.array(z.object({ id: Snowflake, name: z.string().nullable(), color: Hex.nullable(), exists: z.boolean() })),
  users: z.array(z.object({ id: Snowflake, name: z.string().nullable(), avatar: z.url().nullable(), exists: z.boolean() })),
  include_mods: z.boolean(),
});
export type Exemptions = z.infer<typeof Exemptions>;

// anti-brainrot people

export const BrainrotSummary = z.object({
  enabled: z.boolean(),
  watched_channels: z.number().int(),
  hot_users: z.number().int(),
  muted_now: z.number().int(),
  on_repeat_list: z.number().int(),
  lifetime_offenses: z.number().int(),
  actions_24h: z.number().int(),
});
export type BrainrotSummary = z.infer<typeof BrainrotSummary>;

export const Offender = z.object({
  user_id: Snowflake,
  name: z.string().nullable(),
  avatar: z.url().nullable(),
  in_guild: z.boolean(),
  heat: z.number().int(),
  max_heat: z.number().int(),
  cooling_at: Iso.nullable(),
  repeat: z.boolean(),
  repeat_until: Iso.nullable(),
  escalation_level: z.number().int(),
  lifetime_offenses: z.number().int(),
  title: z.string(),
  rank: z.number().int().nullable(),
  muted_until: Iso.nullable(),
});
export type Offender = z.infer<typeof Offender>;

export const OffenderSort = z.enum(["heat", "lifetime"]);
export type OffenderSort = z.infer<typeof OffenderSort>;

export const PardonResult = z.object({
  user_id: Snowflake,
  heat: z.number().int(),
  repeat: z.boolean(),
  lifted_mute: z.boolean(),
});
export type PardonResult = z.infer<typeof PardonResult>;

export const ActionKind = z.enum(["warning", "spam", "mute", "timeout", "pardon", "config"]);
export type ActionKind = z.infer<typeof ActionKind>;

export const ActionSource = z.enum(["auto", "command", "dashboard"]);
export type ActionSource = z.infer<typeof ActionSource>;

export const Action = z.object({
  id: z.string(),
  at: Iso,
  action: ActionKind,
  source: ActionSource,
  applied: z.boolean(),
  target: MemberRef.nullable(),
  actor: MemberRef.nullable(),
  heat: z.number().int().nullable(),
  heat_added: z.number().int().nullable(),
  duration_seconds: z.number().int().nullable(),
  escalation_level: z.number().int().nullable(),
  field: z.string().nullable(),
  before: z.string().nullable(),
  after: z.string().nullable(),
});
export type Action = z.infer<typeof Action>;
