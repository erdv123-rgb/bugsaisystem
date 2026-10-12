import { cookies } from "next/headers";
import { getSessionToken, proxyToBackend, SESSION_COOKIE } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function GET() {
  if (!(await getSessionToken())) {
    return Response.json({ detail: "Please sign in to continue." }, { status: 401 });
  }
  const response = await proxyToBackend("/api/v1/auth/me");
  // Drop an expired or revoked session cookie.
  if (response.status === 401) (await cookies()).delete(SESSION_COOKIE);
  return response;
}
