import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ sessionId: string }> };

// Admin only (enforced by the backend): "Log out" ends that session at once.
export async function POST(_: Request, { params }: Context) {
  const { sessionId } = await params;
  return proxyToBackend(`/api/v1/admin/sessions/${encodeURIComponent(sessionId)}/revoke`, { method: "POST" });
}
