import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ username: string }> };

// Admin only (enforced by the backend): end an account's sign-in lockout early.
export async function POST(_: Request, { params }: Context) {
  const { username } = await params;
  return proxyToBackend(`/api/v1/admin/users/${encodeURIComponent(username)}/unlock`, { method: "POST" });
}
