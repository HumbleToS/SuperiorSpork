import "server-only";
import { z } from "zod";

/**
 * Every environment variable the server reads, validated once and typed. Importing this file from a
 * client component is a build error (`server-only`), which is the point: nothing here can leak.
 */
const schema = z.object({
  APP_URL: z.url().default("https://sprok.umbleh.dev"),
  DISCORD_CLIENT_ID: z.string().regex(/^\d{15,22}$/, "must be the application's snowflake id"),
  DISCORD_CLIENT_SECRET: z.string().min(16),
  /** 32+ bytes, base64 or hex; the JWE key for the session cookie. Rotating it signs everyone out. */
  SESSION_SECRET: z.string().min(43),
  BOT_API_URL: z.url().default("http://superiorspork:8080/internal/v1"),
  BOT_API_TOKEN: z.string().min(16),
  /** Only true when Traefik trusts Cloudflare's ranges; otherwise the header can be spoofed. */
  TRUST_CF_CONNECTING_IP: z
    .enum(["true", "false"])
    .default("false")
    .transform((value) => value === "true"),
  PRIVACY_HOST: z.string().default("privacy.sprok.umbleh.dev"),
  TERMS_HOST: z.string().default("terms.sprok.umbleh.dev"),
});

export type Env = z.infer<typeof schema>;

let cached: Env | undefined;

/** Parsed lazily so `next build` (which has no secrets) never trips on it; the first request does. */
export function env(): Env {
  if (cached) return cached;
  const parsed = schema.safeParse(process.env);
  if (!parsed.success) {
    const missing = parsed.error.issues.map((issue) => `${issue.path.join(".")}: ${issue.message}`).join("; ");
    throw new Error(`Environment is incomplete — ${missing}`);
  }
  cached = parsed.data;
  return cached;
}

/**
 * An absolute URL on the public hostname, for redirects. Route handlers must not build these from
 * `request.url`: under the standalone server that is the container's bind address (0.0.0.0:3000).
 */
export function publicUrl(path: string): URL {
  return new URL(path, env().APP_URL);
}
