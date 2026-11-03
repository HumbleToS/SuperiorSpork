import "server-only";
import { redirect } from "next/navigation";
import { getSession, type Session } from "./session";

/** For layouts and actions: the session or a redirect to the landing page (with a return path). */
export async function requireSession(next?: string): Promise<Session> {
  const session = await getSession();
  if (!session) {
    const url = next ? `/?next=${encodeURIComponent(next)}&reason=expired` : "/?reason=expired";
    redirect(url);
  }
  return session;
}
