import { cookies } from "next/headers";
import { getSessionToken, proxyToBackend, SESSION_COOKIE } from "@/lib/backend";

export const dynamic = "force-dynamic";

const NOT_SIGNED_IN = { detail: "Please sign in to continue." };

// The signed-in user's own profile (read-only fields, last sign-in).
export async function GET() {
  if (!(await getSessionToken())) return Response.json(NOT_SIGNED_IN, { status: 401 });
  const response = await proxyToBackend("/api/v1/auth/profile");
  if (response.status === 401) (await cookies()).delete(SESSION_COOKIE);
  return response;
}

// Change the display name: only { name } is forwarded (the username, email and role never change here).
export async function PATCH(request: Request) {
  if (!(await getSessionToken())) return Response.json(NOT_SIGNED_IN, { status: 401 });
  let body: { name?: unknown } = {};
  try {
    body = await request.json();
  } catch {
    return Response.json({ detail: "Enter your name." }, { status: 400 });
  }
  return proxyToBackend("/api/v1/auth/profile", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: body.name }),
  });
}
