import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; logbookId: string }> };

// Reject a line's AI match: the line counts for nothing (a link it had is removed; the history
// keeps it). The backend allows only the project's member site engineers.
export async function POST(request: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return Response.json({ detail: "Logbook not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/matches/reject`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
