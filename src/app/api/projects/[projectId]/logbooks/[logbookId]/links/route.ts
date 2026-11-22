import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; logbookId: string }> };
const notFound = () => Response.json({ detail: "Logbook not found." }, { status: 404 });

// The verified logbook's activity lines with the AI's matches and the approved links (anyone who
// may open the logbooks).
export async function GET(_: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/links`);
}

// Approve a line's match or choose another activity (other lines are rejected via matches/reject).
// The backend allows only the project's member site engineers, only on verified logbooks.
export async function PUT(request: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/links`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
