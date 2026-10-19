import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; logbookId: string }> };
const notFound = () => Response.json({ detail: "Logbook not found." }, { status: 404 });

// The verified logbook's activity lines and their PERT-CPM links (anyone who may open the project).
export async function GET(_: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/links`);
}

// Link one line (or correct its link) with that day's accomplishment. The backend allows only
// the project's member site engineers, only on verified logbooks, and checks every value.
export async function PUT(request: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/links`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
