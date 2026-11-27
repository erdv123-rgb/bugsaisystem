import { cookies } from "next/headers";
import { getSessionToken, proxyToBackend, SESSION_COOKIE, sessionCookieOptions } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Change the signed-in user's password (the current one is required). The backend ends every
// other session and returns a new one for this browser, which replaces the session cookie.
export async function POST(request: Request) {
  if (!(await getSessionToken())) return Response.json({ detail: "Please sign in to continue." }, { status: 401 });
  let body: { current_password?: unknown; new_password?: unknown; new_password_confirmation?: unknown } = {};
  try {
    body = await request.json();
  } catch {
    return Response.json({ detail: "Enter your current password and the new password twice." }, { status: 400 });
  }
  const response = await proxyToBackend("/api/v1/auth/change-password", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    // Only these fields are forwarded; the account is the signed-in one.
    body: JSON.stringify({
      current_password: body.current_password,
      new_password: body.new_password,
      new_password_confirmation: body.new_password_confirmation,
    }),
  });
  if (!response.ok) return response;

  let data: { access_token?: unknown; expires_in?: unknown } = {};
  try {
    data = await response.json();
  } catch {
    // handled below
  }
  if (typeof data.access_token !== "string") {
    // The password was changed but no new session came back: sign in again.
    (await cookies()).delete(SESSION_COOKIE);
    return Response.json({ detail: "Your password was changed. Please sign in again." }, { status: 502 });
  }
  (await cookies()).set(SESSION_COOKIE, data.access_token, sessionCookieOptions(request, data.expires_in));
  return Response.json({ ok: true });
}
