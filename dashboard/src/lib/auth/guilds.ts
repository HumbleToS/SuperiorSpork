import "server-only";
import { canManage, fetchMyGuilds, guildIconUrl, type DiscordGuild } from "./discord";
import { getGuilds } from "@/lib/bot/client";
import type { GuildSummary } from "@/lib/bot/schemas";
import type { Session } from "./session";

/**
 * The guild picker's two lists: servers the bot says this user manages (the bot is the authority),
 * and servers from the user's own OAuth guild list where they could add the bot. The OAuth list is
 * cached per user for a minute so a few page loads don't burn Discord's rate limit.
 */
const OAUTH_TTL_MS = 60 * 1000;
const cache = new Map<string, { at: number; guilds: DiscordGuild[] }>();

export type AddableGuild = { id: string; name: string; icon: string | null; owner: boolean };

export type GuildLists = { manageable: GuildSummary[]; addable: AddableGuild[]; oauthFailed: boolean };

async function oauthGuilds(session: Session): Promise<DiscordGuild[]> {
  const hit = cache.get(session.userId);
  if (hit && Date.now() - hit.at < OAUTH_TTL_MS) return hit.guilds;
  const guilds = await fetchMyGuilds(session.accessToken);
  cache.set(session.userId, { at: Date.now(), guilds });
  if (cache.size > 5_000) {
    for (const [userId, entry] of cache) if (Date.now() - entry.at > OAUTH_TTL_MS) cache.delete(userId);
  }
  return guilds;
}

export async function guildLists(session: Session): Promise<GuildLists> {
  const manageable = await getGuilds(session.userId);
  const known = new Set(manageable.map((guild) => guild.id));
  try {
    const mine = await oauthGuilds(session);
    const addable = mine
      .filter((guild) => canManage(guild) && !known.has(guild.id))
      .map((guild) => ({ id: guild.id, name: guild.name, icon: guildIconUrl(guild), owner: guild.owner }))
      .sort((a, b) => a.name.localeCompare(b.name));
    return { manageable, addable, oauthFailed: false };
  } catch (error) {
    console.warn("oauth guild list failed:", error instanceof Error ? error.message : error);
    return { manageable, addable: [], oauthFailed: true };
  }
}

export function forgetGuilds(userId: string): void {
  cache.delete(userId);
}
