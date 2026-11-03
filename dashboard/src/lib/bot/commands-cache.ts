import "server-only";
import { getCommands } from "./client";
import type { CommandsIndex } from "./schemas";

/**
 * The command reference changes only when the bot deploys, so it is cached in memory for a few
 * minutes and, if the bot is unreachable when it expires, the last good copy is served instead.
 */
const TTL_MS = 5 * 60 * 1000;

type Entry = { index: CommandsIndex; fetchedAt: number };

let entry: Entry | undefined;
let inflight: Promise<CommandsIndex> | undefined;

export type CachedCommands = { index: CommandsIndex; stale: boolean; fetchedAt: Date };

export async function getCommandsCached(): Promise<CachedCommands | null> {
  const now = Date.now();
  if (entry && now - entry.fetchedAt < TTL_MS) {
    return { index: entry.index, stale: false, fetchedAt: new Date(entry.fetchedAt) };
  }
  try {
    inflight ??= getCommands();
    const index = await inflight;
    entry = { index, fetchedAt: Date.now() };
    return { index, stale: false, fetchedAt: new Date(entry.fetchedAt) };
  } catch (error) {
    console.warn("commands refresh failed, serving the last good copy if any:", error instanceof Error ? error.message : error);
    if (entry) return { index: entry.index, stale: true, fetchedAt: new Date(entry.fetchedAt) };
    return null;
  } finally {
    inflight = undefined;
  }
}
