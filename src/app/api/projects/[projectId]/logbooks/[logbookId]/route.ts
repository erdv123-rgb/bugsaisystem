import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; logbookId: string }> };
const notFound = () => Response.json({ detail: "Logbook not found." }, { status: 404 });

// One logbook with its extracted and reviewed values (anyone who may open the project).
export async function GET(_: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}`);
}

// Save the site engineer's corrections (the backend checks the role, membership and every value).
export async function PUT(request: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}

// Delete an unverified draft and its scan (verified logbooks are kept by the backend).
export async function DELETE(_: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}`, { method: "DELETE" });
}
