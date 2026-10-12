import { cookies } from "next/headers";
import { proxyToBackend, SESSION_COOKIE, sessionCookieOptions, SETUP_COOKIE, SETUP_COOKIE_PATH } from "@/lib/backend";

export const dynamic = "force-dynamic";

const NO_SETUP = { detail: "There is no account setup in progress." };

async function clearSetupCookie() {
  (await cookies()).set(SETUP_COOKIE, "", { httpOnly: true, path: SETUP_COOKIE_PATH, maxAge: 0 });
}

// Is a Google-verified account waiting for its password? Returns { username, email }.
export async function GET() {
  const setupToken = (await cookies()).get(SETUP_COOKIE)?.value;
  if (!setupToken) return Response.json(NO_SETUP, { status: 404 });

  const response = await proxyToBackend(
    "/api/v1/auth/password-setup/info",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ setup_token: setupToken }) },
    { auth: false },
  );
  if (!response.ok && response.status < 500) await clearSetupCookie();
  return response;
}

// Create the Construction System password (never the Google password), then sign in.
export async function POST(request: Request) {
  const setupToken = (await cookies()).get(SETUP_COOKIE)?.value;
  if (!setupToken) return Response.json(NO_SETUP, { status: 404 });

  let body: { password?: unknown; password_confirmation?: unknown } = {};
  try {
    body = await request.json();
  } catch {
    return Response.json({ detail: "Enter and confirm your new password." }, { status: 400 });
  }

  const response = await proxyToBackend(
    "/api/v1/auth/password-setup",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // Only these fields are forwarded; the account comes from the signed setup token.
      body: JSON.stringify({ setup_token: setupToken, password: body.password, password_confirmation: body.password_confirmation }),
    },
    { auth: false },
  );
  if (!response.ok) {
    if (response.status === 400 || response.status === 403 || response.status === 409) await clearSetupCookie();
    return response;
  }

  let data: { access_token?: unknown; expires_in?: unknown; username?: unknown; role?: unknown } = {};
  try {
    data = await response.json();
  } catch {
    // handled below
  }
  if (typeof data.access_token !== "string" || typeof data.username !== "string") {
    return Response.json({ detail: "Account setup failed. Please try again." }, { status: 502 });
  }

  const cookieStore = await cookies();
  cookieStore.set(SESSION_COOKIE, data.access_token, sessionCookieOptions(request, data.expires_in));
  cookieStore.set(SETUP_COOKIE, "", { httpOnly: true, path: SETUP_COOKIE_PATH, maxAge: 0 });
  return Response.json({ username: data.username, role: data.role });
}
