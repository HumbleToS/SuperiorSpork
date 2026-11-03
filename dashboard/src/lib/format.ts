/** Pure formatting helpers shared by server and client components. No secrets, no fetches. */

const UNITS: ReadonlyArray<[label: string, seconds: number]> = [
  ["d", 86_400],
  ["h", 3_600],
  ["m", 60],
  ["s", 1],
];

/** 600 → "10m", 5400 → "1h 30m", 0 → "0s". */
export function formatDuration(totalSeconds: number): string {
  if (!Number.isFinite(totalSeconds) || totalSeconds <= 0) return "0s";
  let rest = Math.round(totalSeconds);
  const parts: string[] = [];
  for (const [label, seconds] of UNITS) {
    if (rest >= seconds) {
      parts.push(`${Math.floor(rest / seconds)}${label}`);
      rest %= seconds;
    }
    if (parts.length === 2) break;
  }
  return parts.join(" ");
}

/** The bot's own wording: 300 → "5 minutes", 7200 → "2 hours", 172800 → "2 days". */
export function describeDuration(totalSeconds: number): string {
  const plural = (n: number, unit: string) => `${n.toLocaleString("en-US")} ${unit}${n === 1 ? "" : "s"}`;
  if (totalSeconds < 3_600) return plural(Math.max(1, Math.floor(totalSeconds / 60)), "minute");
  if (totalSeconds < 2 * 86_400) return plural(Math.floor(totalSeconds / 3_600), "hour");
  return plural(Math.floor(totalSeconds / 86_400), "day");
}

/** "5m", "2h", "1d 12h", "90" (minutes) → seconds, or null when unreadable. */
export function parseDuration(text: string): number | null {
  const trimmed = text.trim().toLowerCase();
  if (!trimmed) return null;
  if (/^\d+$/.test(trimmed)) return Number(trimmed) * 60;
  const matches = trimmed.match(/^(\d+\s*[smhd]\s*)+$/) ? trimmed.matchAll(/(\d+)\s*([smhd])/g) : null;
  if (!matches) return null;
  const multiplier: Record<string, number> = { s: 1, m: 60, h: 3_600, d: 86_400 };
  let total = 0;
  for (const [, amount, unit] of matches) total += Number(amount) * (multiplier[unit] ?? 0);
  return total > 0 ? total : null;
}

export function formatNumber(n: number): string {
  return n.toLocaleString("en-US");
}

export function relativeTime(iso: string, now = Date.now()): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "";
  const diff = Math.round((then - now) / 1000);
  const abs = Math.abs(diff);
  const formatter = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  if (abs < 60) return formatter.format(diff, "second");
  if (abs < 3_600) return formatter.format(Math.round(diff / 60), "minute");
  if (abs < 86_400) return formatter.format(Math.round(diff / 3_600), "hour");
  return formatter.format(Math.round(diff / 86_400), "day");
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

/** Turns "mute_seconds" + "300" → "5 minutes" and so on, for the activity feed's config rows. */
export function describeConfigValue(field: string | null, value: string | null): string {
  if (value === null) return "—";
  switch (field) {
    case "mute_seconds":
    case "warn_delete_seconds":
      return value === "0" && field === "warn_delete_seconds" ? "kept" : describeDuration(Number(value));
    case "ladder_seconds":
      return value
        .split(",")
        .filter(Boolean)
        .map((step) => describeDuration(Number(step)))
        .join(" → ");
    case "enabled":
    case "delete_messages":
    case "include_mods":
      return value === "true" ? "on" : "off";
    case "channel_ids":
    case "modlog_channel_id":
      return `#${value}`;
    case "exempt_role_ids":
    case "mute_role_id":
      return `@role ${value}`;
    case "exempt_user_ids":
      return `@user ${value}`;
    default:
      return value;
  }
}

export const FIELD_LABELS: Record<string, string> = {
  enabled: "Anti-brainrot",
  channel_ids: "Watched channel",
  added_terms: "Custom term",
  removed_terms: "Default term off",
  allowed_terms: "Allowed word",
  exempt_role_ids: "Exempt role",
  exempt_user_ids: "Exempt member",
  mute_mode: "Mute mode",
  mute_role_id: "Muted role",
  mute_seconds: "Mute duration",
  ladder_seconds: "Repeat ladder",
  warn_delete_seconds: "Warnings",
  delete_messages: "Delete offending messages",
  include_mods: "Moderators included",
  modlog_channel_id: "Mod log",
};
