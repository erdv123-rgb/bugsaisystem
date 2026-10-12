import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// Remove a member (the backend checks the caller's role and project access).
export async function DELETE(_: Request, { params }: { params: Promise<{ projectId: string; userId: string }> }) {
  const { projectId, userId } = await params;
  if (!isUuid(projectId) || !isUuid(userId)) return Response.json({ detail: "Not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/members/${userId}`, { method: "DELETE" });
}
