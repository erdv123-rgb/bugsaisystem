import { cookies } from "next/headers";
import { SESSION_COOKIE, SETUP_COOKIE, SETUP_COOKIE_PATH } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function POST() {
  const cookieStore = await cookies();
  cookieStore.delete(SESSION_COOKIE);
  // Also cancels an unfinished "create your password" step.
  cookieStore.set(SETUP_COOKIE, "", { httpOnly: true, path: SETUP_COOKIE_PATH, maxAge: 0 });
  return Response.json({ ok: true });
}
