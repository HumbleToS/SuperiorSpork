import "server-only";
import * as oauth from "oauth4webapi";
import { z } from "zod";
import { env } from "@/lib/env";

/**
 * Discord OAuth2 (authorization code with PKCE and state) through oauth4webapi. Scopes: identify guilds.
 * Redirect URI: {APP_URL}/api/auth/callback/discord — register that exact string in the Developer Portal.
 */
export const SCOPES = "identify guilds";
export const CALLBACK_PATH = "/api/auth/callback/discord";

const DISCORD_API = "https://discord.com/api/v10";

const server: oauth.AuthorizationServer = {
  issuer: "https://discord.com",
  authorization_endpoint: "https://discord.com/oauth2/authorize",
  token_endpoint: "https://discord.com/api/oauth2/token",
};

function client(): { client: oauth.Client; auth: oauth.ClientAuth; redirectUri: string } {
  const { DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET, APP_URL } = env();
  return {
    client: { client_id: DISCORD_CLIENT_ID },
    auth: oauth.ClientSecretPost(DISCORD_CLIENT_SECRET),
    redirectUri: new URL(CALLBACK_PATH, APP_URL).toString(),
  };
}

export type LoginStart = { url: string; state: string; codeVerifier: string };

export async function startLogin(): Promise<LoginStart> {
  const { client: c, redirectUri } = client();
  const state = oauth.generateRandomState();
  const codeVerifier = oauth.generateRandomCodeVerifier();
  const codeChallenge = await oauth.calculatePKCECodeChallenge(codeVerifier);
  const url = new URL(server.authorization_endpoint as string);
  url.searchParams.set("client_id", c.client_id);
  url.searchParams.set("redirect_uri", redirectUri);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("scope", SCOPES);
  url.searchParams.set("state", state);
  url.searchParams.set("code_challenge", codeChallenge);
  url.searchParams.set("code_challenge_method", "S256");
  return { url: url.toString(), state, codeVerifier };
}

export type Tokens = { accessToken: string; expiresAt: number; scope: string };

/** Validates state, exchanges the code (PKCE + client secret), and returns the access token. */
export async function finishLogin(query: URLSearchParams, expectedState: string, codeVerifier: string): Promise<Tokens> {
  const { client: c, auth, redirectUri } = client();
  const params = oauth.validateAuthResponse(server, c, query, expectedState);
  const response = await oauth.authorizationCodeGrantRequest(server, c, auth, params, redirectUri, codeVerifier);
  const tokens = await oauth.processAuthorizationCodeResponse(server, c, response);
  const expiresIn = typeof tokens.expires_in === "number" ? tokens.expires_in : 7 * 86_400;
  return {
    accessToken: tokens.access_token,
    expiresAt: Math.floor(Date.now() / 1000) + expiresIn,
    scope: tokens.scope ?? SCOPES,
  };
}

const DiscordUser = z.object({
  id: z.string(),
  username: z.string(),
  global_name: z.string().nullable().optional(),
  avatar: z.string().nullable(),
});
export type DiscordUser = z.infer<typeof DiscordUser>;

const DiscordGuild = z.object({
  id: z.string(),
  name: z.string(),
  icon: z.string().nullable(),
  owner: z.boolean(),
  permissions: z.string(),
});
export type DiscordGuild = z.infer<typeof DiscordGuild>;

async function discordGet<T extends z.ZodType>(schema: T, path: string, accessToken: string): Promise<z.infer<T>> {
  const response = await oauth.protectedResourceRequest(accessToken, "GET", new URL(`${DISCORD_API}${path}`), undefined, null, {
    signal: AbortSignal.timeout(8_000),
  });
  if (!response.ok) throw new Error(`Discord answered ${response.status} for ${path}`);
  const parsed = schema.safeParse(await response.json());
  if (!parsed.success) throw new Error(`Discord answered ${path} in an unexpected shape`);
  return parsed.data as z.infer<T>;
}

export const fetchMe = (accessToken: string) => discordGet(DiscordUser, "/users/@me", accessToken);
export const fetchMyGuilds = (accessToken: string) => discordGet(DiscordGuild.array(), "/users/@me/guilds", accessToken);

export function avatarUrl(user: DiscordUser): string | null {
  if (!user.avatar) return null;
  const ext = user.avatar.startsWith("a_") ? "gif" : "png";
  return `https://cdn.discordapp.com/avatars/${user.id}/${user.avatar}.${ext}?size=128`;
}

export function guildIconUrl(guild: DiscordGuild): string | null {
  if (!guild.icon) return null;
  const ext = guild.icon.startsWith("a_") ? "gif" : "png";
  return `https://cdn.discordapp.com/icons/${guild.id}/${guild.icon}.${ext}?size=128`;
}

const MANAGE_GUILD = 1n << 5n;
const ADMINISTRATOR = 1n << 3n;

export function canManage(guild: DiscordGuild): boolean {
  const bits = BigInt(guild.permissions);
  return guild.owner || (bits & ADMINISTRATOR) !== 0n || (bits & MANAGE_GUILD) !== 0n;
}
