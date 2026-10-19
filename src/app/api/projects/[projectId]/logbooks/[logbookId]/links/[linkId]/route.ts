import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; logbookId: string; linkId: string }> };

// Remove a line's link and its accomplishment (the backend keeps the change history).
export async function DELETE(_: Request, { params }: Context) {
  const { projectId, logbookId, linkId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId) || !isUuid(linkId)) return Response.json({ detail: "Link not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/links/${linkId}`, { method: "DELETE" });
}
