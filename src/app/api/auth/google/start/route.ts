import { NextResponse } from "next/server";
import { normalizeAuthErrorCode } from "@/lib/auth-errors";
import { OAUTH_COOKIE, OAUTH_COOKIE_PATH, proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

const GOOGLE_AUTHORIZATION_PREFIX = "https://accounts.google.com/";
const TRANSACTION_SECONDS = 10 * 60;

// "Continue with Google": asks the backend for Google's authorization URL (with state,
// nonce and PKCE), keeps the signed transaction in a short-lived httpOnly cookie, and
// sends the browser to Google.
export async function GET(request: Request) {
  const home = (code: string) => {
    const target = new URL("/", request.url);
    target.searchParams.set("auth_error", code);
    return NextResponse.redirect(target, 303);
  };

  const response = await proxyToBackend("/api/v1/auth/google/start", { method: "POST" }, { auth: false });
  let data: { authorization_url?: unknown; transaction?: unknown; error_code?: unknown } = {};
  try {
    data = await response.json();
  } catch {
    // handled below
  }
  if (!response.ok) return home(normalizeAuthErrorCode(data.error_code));

  const { authorization_url: authorizationUrl, transaction } = data;
  if (
    typeof authorizationUrl !== "string" ||
    !authorizationUrl.startsWith(GOOGLE_AUTHORIZATION_PREFIX) ||
    typeof transaction !== "string"
  ) {
    return home("google_failed");
  }

  const redirect = NextResponse.redirect(authorizationUrl, 303);
  redirect.cookies.set(OAUTH_COOKIE, transaction, {
    httpOnly: true,
    // Lax (not Strict) so the cookie is sent when Google redirects back to the callback.
    sameSite: "lax",
    secure: new URL(request.url).protocol === "https:",
    path: OAUTH_COOKIE_PATH,
    maxAge: TRANSACTION_SECONDS,
  });
  return redirect;
}
