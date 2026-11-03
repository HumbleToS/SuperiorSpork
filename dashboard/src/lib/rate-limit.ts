import "server-only";
import { headers } from "next/headers";
import { env } from "@/lib/env";

/**
 * A small in-memory sliding window, per key. Enough for one container; keys are "login:<ip>",
 * "mutate:<user>", and so on. The client IP is only trusted from CF-Connecting-IP when the
 * deployment says Traefik trusts Cloudflare's ranges (TRUST_CF_CONNECTING_IP); otherwise we fall
 * back to the address Traefik forwarded, which behind Cloudflare is the edge — coarse, but honest.
 */
type Bucket = number[];
const buckets = new Map<string, Bucket>();

export type Limit = { max: number; windowMs: number };

export const LIMITS = {
  login: { max: 10, windowMs: 10 * 60 * 1000 },
  mutation: { max: 60, windowMs: 60 * 1000 },
} as const satisfies Record<string, Limit>;

export function take(key: string, limit: Limit, now = Date.now()): { ok: boolean; retryAfterMs: number } {
  const since = now - limit.windowMs;
  const bucket = (buckets.get(key) ?? []).filter((at) => at > since);
  if (bucket.length >= limit.max) {
    buckets.set(key, bucket);
    return { ok: false, retryAfterMs: bucket[0] + limit.windowMs - now };
  }
  bucket.push(now);
  buckets.set(key, bucket);
  if (buckets.size > 10_000) {
    for (const [k, b] of buckets) if (!b.some((at) => at > since)) buckets.delete(k);
  }
  return { ok: true, retryAfterMs: 0 };
}

export async function clientIp(): Promise<string> {
  const h = await headers();
  if (env().TRUST_CF_CONNECTING_IP) {
    const cf = h.get("cf-connecting-ip");
    if (cf) return cf;
  }
  const forwarded = h.get("x-forwarded-for");
  if (forwarded) return forwarded.split(",")[0].trim();
  return h.get("x-real-ip") ?? "unknown";
}

export function _resetForTests(): void {
  buckets.clear();
}
