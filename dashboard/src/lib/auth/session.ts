import "server-only";
import { cookies } from "next/headers";
import { EncryptJWT, jwtDecrypt, base64url } from "jose";
import { z } from "zod";
import { env } from "@/lib/env";

/**
 * Stateless sessions: one encrypted (JWE, dir + A256GCM) httpOnly cookie holding the minimum, whose
 * lifetime is the Discord access token's. No database, nothing to clean up; sign in again when it ends.
 */
export const SESSION_COOKIE = "sprok_session";
const ISSUER = "sprok-dashboard";

export const Session = z.object({
  userId: z.string().regex(/^\d{15,22}$/),
  username: z.string(),
  displayName: z.string(),
  avatar: z.url().nullable(),
  accessToken: z.string(),
  /** Unix seconds; the Discord token's expiry, which is also the cookie's. */
  expiresAt: z.number().int(),
});
export type Session = z.infer<typeof Session>;

let keyCache: Uint8Array | undefined;

function key(): Uint8Array {
  if (keyCache) return keyCache;
  const secret = env().SESSION_SECRET;
  const bytes = /^[0-9a-f]{64}$/i.test(secret) ? Uint8Array.from(Buffer.from(secret, "hex")) : base64url.decode(secret);
  if (bytes.length < 32) throw new Error("SESSION_SECRET must decode to at least 32 bytes");
  keyCache = bytes.subarray(0, 32);
  return keyCache;
}

export async function sealSession(session: Session): Promise<string> {
  return new EncryptJWT({ ...session })
    .setProtectedHeader({ alg: "dir", enc: "A256GCM" })
    .setIssuer(ISSUER)
    .setIssuedAt()
    .setExpirationTime(session.expiresAt)
    .encrypt(key());
}

export async function openSession(token: string): Promise<Session | null> {
  try {
    const { payload } = await jwtDecrypt(token, key(), { issuer: ISSUER });
    const parsed = Session.safeParse(payload);
    if (!parsed.success) return null;
    if (parsed.data.expiresAt <= Math.floor(Date.now() / 1000)) return null;
    return parsed.data;
  } catch {
    return null;
  }
}

/** The current session, or null. Reads the cookie once per request. */
export async function getSession(): Promise<Session | null> {
  const store = await cookies();
  const raw = store.get(SESSION_COOKIE)?.value;
  return raw ? openSession(raw) : null;
}

export function sessionCookieOptions(expiresAt: number) {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV !== "development",
    sameSite: "lax" as const,
    path: "/",
    expires: new Date(expiresAt * 1000),
  };
}

export const CLEARED_COOKIE = { httpOnly: true, secure: process.env.NODE_ENV !== "development", sameSite: "lax" as const, path: "/", maxAge: 0 };
