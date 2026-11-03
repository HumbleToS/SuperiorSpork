import "server-only";
import { z } from "zod";
import { env } from "@/lib/env";
import * as S from "./schemas";

/**
 * The only way the dashboard talks to the bot. Server-only: the base URL and token never reach a
 * client bundle. Every response is parsed through the contract's zod schema before anything uses it.
 */

const TIMEOUT_MS = 8_000;

/** The bot did not answer usefully: network error, timeout, 5xx, 401 (misconfigured token), or a bad body. */
export class BotUnreachableError extends Error {
  constructor(message: string, options?: { cause?: unknown }) {
    super(message, options);
    this.name = "BotUnreachableError";
  }
}

/** The bot answered with a refusal the admin can act on. `message` is safe to show as-is. */
export class BotApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly field: string | undefined;
  readonly problems: readonly string[];
  /** For a partially applied list update: the list as it now stands. */
  readonly data: unknown;

  constructor(status: number, body: S.ApiErrorBody, data: unknown) {
    super(body.message);
    this.name = "BotApiError";
    this.status = status;
    this.code = body.code;
    this.field = body.field;
    this.problems = body.problems ?? [];
    this.data = data;
  }
}

type CallOptions = {
  method?: "GET" | "POST" | "PUT" | "PATCH";
  body?: unknown;
  /** The acting Discord user; sent as X-Acting-User-Id so the bot does its own permission check. */
  userId?: string;
  query?: Record<string, string | number | undefined>;
};

async function request(path: string, options: CallOptions): Promise<{ status: number; json: unknown }> {
  const { BOT_API_URL, BOT_API_TOKEN } = env();
  const url = new URL(`${BOT_API_URL.replace(/\/$/, "")}${path}`);
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value !== undefined) url.searchParams.set(key, String(value));
  }
  const headers: Record<string, string> = { Authorization: `Bearer ${BOT_API_TOKEN}`, Accept: "application/json" };
  if (options.userId) headers["X-Acting-User-Id"] = options.userId;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (cause) {
    throw new BotUnreachableError("The bot is unreachable right now.", { cause });
  }
  if (response.status === 401) {
    throw new BotUnreachableError("The bot rejected the dashboard's token; check BOT_API_TOKEN on both sides.");
  }
  if (response.status >= 500) {
    throw new BotUnreachableError(`The bot answered ${response.status}.`);
  }
  let json: unknown;
  try {
    json = await response.json();
  } catch (cause) {
    throw new BotUnreachableError("The bot answered with something that isn't JSON.", { cause });
  }
  return { status: response.status, json };
}

const Envelope = z.object({ ok: z.literal(true), data: z.unknown() });
const PagedEnvelope = z.object({ ok: z.literal(true), data: z.array(z.unknown()), page: S.PageMeta });

function mismatch(path: string, issues: unknown): never {
  console.error("bot contract mismatch on", path, issues);
  throw new BotUnreachableError("The bot answered in a shape the dashboard doesn't understand.");
}

async function call<T extends z.ZodType>(schema: T, path: string, options: CallOptions = {}): Promise<z.infer<T>> {
  const { status, json } = await request(path, options);
  const failure = S.Failure.safeParse(json);
  if (failure.success) throw new BotApiError(status, failure.data.error, failure.data.data);
  const envelope = Envelope.safeParse(json);
  if (!envelope.success) mismatch(path, envelope.error.issues.slice(0, 5));
  const parsed = schema.safeParse(envelope.data.data);
  if (!parsed.success) mismatch(path, parsed.error.issues.slice(0, 5));
  return parsed.data as z.infer<T>;
}

export type Page<T> = { items: T[]; page: S.PageMeta };

async function callPaged<T extends z.ZodType>(item: T, path: string, options: CallOptions = {}): Promise<Page<z.infer<T>>> {
  const { status, json } = await request(path, options);
  const failure = S.Failure.safeParse(json);
  if (failure.success) throw new BotApiError(status, failure.data.error, failure.data.data);
  const envelope = PagedEnvelope.safeParse(json);
  if (!envelope.success) mismatch(path, envelope.error.issues.slice(0, 5));
  const parsed = z.array(item).safeParse(envelope.data.data);
  if (!parsed.success) mismatch(path, parsed.error.issues.slice(0, 5));
  return { items: parsed.data as z.infer<T>[], page: envelope.data.page };
}

// the process

export async function botHealth(): Promise<{ ok: boolean; detail: string; latency_ms?: number; guilds?: number }> {
  try {
    const health = await call(S.Health, "/health");
    return { ok: health.ready, detail: "ready", latency_ms: health.latency_ms, guilds: health.guilds };
  } catch (error) {
    if (error instanceof BotApiError) return { ok: false, detail: error.message };
    return { ok: false, detail: error instanceof Error ? error.message : "unreachable" };
  }
}

export const getApp = () => call(S.AppInfo, "/app");
export const getCommands = () => call(S.CommandsIndex, "/commands");
export const getBrainrotDefaults = () => call(S.BrainrotDefaults, "/brainrot/defaults");

// guilds

export const getGuilds = (userId: string) => call(S.GuildSummary.array(), "/guilds", { userId });
export const getGuildMeta = (guildId: string, userId: string) => call(S.GuildMeta, `/guilds/${guildId}/meta`, { userId });
export const searchMembers = (guildId: string, userId: string, q: string) =>
  call(S.MemberRef.array(), `/guilds/${guildId}/members/search`, { userId, query: { q } });
export const getMember = (guildId: string, userId: string, memberId: string) =>
  call(S.MemberRef, `/guilds/${guildId}/members/${memberId}`, { userId });

// anti-brainrot

const brainrot = (guildId: string, tail: string) => `/guilds/${guildId}/brainrot${tail}`;

export const getBrainrotConfig = (guildId: string, userId: string) => call(S.BrainrotConfig, brainrot(guildId, "/config"), { userId });
export const patchBrainrotConfig = (guildId: string, userId: string, patch: S.BrainrotConfigPatch) =>
  call(S.BrainrotConfig, brainrot(guildId, "/config"), { userId, method: "PATCH", body: patch });

export const getChannels = (guildId: string, userId: string) => call(S.ChannelsList, brainrot(guildId, "/channels"), { userId });
export const putChannels = (guildId: string, userId: string, channelIds: string[]) =>
  call(S.ChannelsList, brainrot(guildId, "/channels"), { userId, method: "PUT", body: { channel_ids: channelIds } });

export const getTerms = (guildId: string, userId: string) => call(S.TermsLists, brainrot(guildId, "/terms"), { userId });
export const putTerms = (guildId: string, userId: string, lists: { added?: string[]; removed?: string[] }) =>
  call(S.TermsLists, brainrot(guildId, "/terms"), { userId, method: "PUT", body: lists });

export const getAllowlist = (guildId: string, userId: string) => call(S.Allowlist, brainrot(guildId, "/allowlist"), { userId });
export const putAllowlist = (guildId: string, userId: string, allowed: string[]) =>
  call(S.Allowlist, brainrot(guildId, "/allowlist"), { userId, method: "PUT", body: { allowed } });

export const getExemptions = (guildId: string, userId: string) => call(S.Exemptions, brainrot(guildId, "/exemptions"), { userId });
export const putExemptions = (guildId: string, userId: string, lists: { role_ids?: string[]; user_ids?: string[] }) =>
  call(S.Exemptions, brainrot(guildId, "/exemptions"), { userId, method: "PUT", body: lists });

export const getBrainrotSummary = (guildId: string, userId: string) => call(S.BrainrotSummary, brainrot(guildId, "/summary"), { userId });

export const getOffenders = (guildId: string, userId: string, page: number, sort: S.OffenderSort, perPage = 25) =>
  callPaged(S.Offender, brainrot(guildId, "/offenders"), { userId, query: { page, per_page: perPage, sort } });

export const pardon = (guildId: string, userId: string, targetId: string, amount: number) =>
  call(S.PardonResult, brainrot(guildId, "/pardon"), { userId, method: "POST", body: { user_id: targetId, amount } });

export const getActions = (
  guildId: string,
  userId: string,
  page: number,
  filters: { action?: S.ActionKind; source?: S.ActionSource } = {},
  perPage = 25,
) => callPaged(S.Action, brainrot(guildId, "/actions"), { userId, query: { page, per_page: perPage, ...filters } });
