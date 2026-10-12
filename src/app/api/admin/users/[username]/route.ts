import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Admin only (enforced by the backend): change a user's role or active status.
export async function PATCH(request: Request, { params }: { params: Promise<{ username: string }> }) {
  const { username } = await params;
  return proxyToBackend(`/api/v1/admin/users/${encodeURIComponent(username)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
