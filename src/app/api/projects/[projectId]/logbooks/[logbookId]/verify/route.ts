import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// Save the final values and verify the logbook (the backend refuses while values need review).
export async function POST(request: Request, { params }: { params: Promise<{ projectId: string; logbookId: string }> }) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return Response.json({ detail: "Logbook not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/verify`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
