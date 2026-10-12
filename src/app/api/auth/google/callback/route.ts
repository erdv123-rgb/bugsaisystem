import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { normalizeAuthErrorCode } from "@/lib/auth-errors";
import {
  OAUTH_COOKIE,
  OAUTH_COOKIE_PATH,
  proxyToBackend,
  SESSION_COOKIE,
  sessionCookieOptions,
  SETUP_COOKIE,
  SETUP_COOKIE_PATH,
} from "@/lib/backend";

export const dynamic = "force-dynamic";

// Google redirects here after the user signs in (this is GOOGLE_REDIRECT_URI).
// The backend checks the state against the signed transaction cookie and redeems the code
// with Google. An account that already has a password gets the application's normal
// session (same httpOnly cookie as a password sign-in). An account without a password gets
// a short-lived setup cookie instead, and the page asks the user to create a password.
// Always redirects to the home page; errors are passed as a short code only (never
// Google's response, codes or tokens).
export async function GET(request: NextRequest) {
  const finish = (errorCode?: string) => {
    const target = new URL("/", request.url);
    if (errorCode) target.searchParams.set("auth_error", errorCode);
    const response = NextResponse.redirect(target, 303);
    // The transaction is single-use.
    response.cookies.set(OAUTH_COOKIE, "", { httpOnly: true, path: OAUTH_COOKIE_PATH, maxAge: 0 });
    return response;
  };

  const params = request.nextUrl.searchParams;
  const googleError = params.get("error");
  if (googleError) return finish(googleError === "access_denied" ? "google_cancelled" : "google_failed");

  const code = params.get("code");
  const state = params.get("state");
  const transaction = request.cookies.get(OAUTH_COOKIE)?.value;
  if (!code || !state || !transaction) return finish("invalid_state");

  const backendResponse = await proxyToBackend(
    "/api/v1/auth/google/callback",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, state, transaction }),
    },
    { auth: false },
  );
  let data: {
    access_token?: unknown;
    expires_in?: unknown;
    error_code?: unknown;
    setup_required?: unknown;
    setup_token?: unknown;
  } = {};
  try {
    data = await backendResponse.json();
  } catch {
    // handled below
  }
  if (!backendResponse.ok) return finish(normalizeAuthErrorCode(data.error_code));

  if (data.setup_required === true && typeof data.setup_token === "string") {
    // Verified by Google, but no password for this system yet: no session is created.
    // The page shows "Create your password" and finishes registration.
    const response = finish();
    response.cookies.set(SETUP_COOKIE, data.setup_token, {
      httpOnly: true,
      sameSite: "strict",
      secure: new URL(request.url).protocol === "https:",
      path: SETUP_COOKIE_PATH,
      maxAge: typeof data.expires_in === "number" && data.expires_in > 0 ? data.expires_in : 15 * 60,
    });
    return response;
  }
  if (typeof data.access_token !== "string") return finish("google_failed");

  const response = finish();
  response.cookies.set(SESSION_COOKIE, data.access_token, sessionCookieOptions(request, data.expires_in));
  return response;
}
