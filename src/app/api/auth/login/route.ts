import { cookies } from "next/headers";
import { proxyToBackend, SESSION_COOKIE, sessionCookieOptions } from "@/lib/backend";

export const dynamic = "force-dynamic";

type LoginResponse = { access_token?: unknown; expires_in?: unknown; username?: unknown; role?: unknown };

export async function POST(request: Request) {
  const response = await proxyToBackend(
    "/api/v1/auth/login",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: await request.text() },
    { auth: false },
  );
  if (!response.ok) return response;

  let data: LoginResponse;
  try {
    data = (await response.json()) as LoginResponse;
  } catch {
    data = {};
  }
  if (typeof data.access_token !== "string" || typeof data.username !== "string") {
    return Response.json({ detail: "Sign-in failed. Please try again." }, { status: 502 });
  }

  // The session token stays in an httpOnly cookie: page scripts can never read it.
  (await cookies()).set(SESSION_COOKIE, data.access_token, sessionCookieOptions(request, data.expires_in));
  return Response.json({ username: data.username, role: data.role });
}
