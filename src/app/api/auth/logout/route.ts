import { cookies } from "next/headers";
import { proxyToBackend, SESSION_COOKIE, SETUP_COOKIE, SETUP_COOKIE_PATH } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function POST() {
  const cookieStore = await cookies();
  // End the session on the backend too, so the token is refused even if it was copied. The
  // cookie is removed whatever the backend answers (an expired session is simply gone).
  if (cookieStore.get(SESSION_COOKIE)) await proxyToBackend("/api/v1/auth/logout", { method: "POST" });
  cookieStore.delete(SESSION_COOKIE);
  // Also cancels an unfinished "create your password" step.
  cookieStore.set(SETUP_COOKIE, "", { httpOnly: true, path: SETUP_COOKIE_PATH, maxAge: 0 });
  return Response.json({ ok: true });
}
