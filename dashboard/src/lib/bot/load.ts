import "server-only";
import { notFound } from "next/navigation";
import { BotApiError, BotUnreachableError } from "./client";

export type Loaded<T> = { ok: true; data: T } | { ok: false; offline: string };

/**
 * For pages: "the bot is unreachable" becomes a value the page renders instead of a crash, and a
 * refusal about the guild itself (not a member, no Manage Server, bot not in it) becomes the 404
 * page — the layout reaches the same conclusion, but layouts and pages render in parallel.
 */
export async function load<T>(work: () => Promise<T>): Promise<Loaded<T>> {
  try {
    return { ok: true, data: await work() };
  } catch (error) {
    if (error instanceof BotUnreachableError) return { ok: false, offline: error.message };
    if (error instanceof BotApiError && (error.code === "forbidden" || error.code === "guild_not_found")) notFound();
    throw error;
  }
}
