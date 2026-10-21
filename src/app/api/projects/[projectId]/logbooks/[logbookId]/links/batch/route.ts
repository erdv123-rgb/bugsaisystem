import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; logbookId: string }> };

// Save several lines' links with their accomplishment together ("Save all matched lines"). The
// backend allows only the project's member site engineers, checks every line first and saves all
// of them or none.
export async function PUT(request: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return Response.json({ detail: "Logbook not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/links/batch`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
