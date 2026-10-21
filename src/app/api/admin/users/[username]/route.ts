import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ username: string }> };

// Admin only (enforced by the backend): change a user's role or active status.
export async function PATCH(request: Request, { params }: Context) {
  const { username } = await params;
  return proxyToBackend(`/api/v1/admin/users/${encodeURIComponent(username)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}

// Admin only (enforced by the backend): delete the account, confirmed with { confirm_username }.
export async function DELETE(request: Request, { params }: Context) {
  const { username } = await params;
  return proxyToBackend(`/api/v1/admin/users/${encodeURIComponent(username)}`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
