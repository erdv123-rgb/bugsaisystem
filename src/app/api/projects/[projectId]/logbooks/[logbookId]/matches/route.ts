import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; logbookId: string }> };

// Let the AI match the verified logbook's activity lines to the PERT-CPM again ("Match lines",
// "Match again"; one Gemini call). The backend allows only the project's member site engineers
// and keeps the lines already decided on.
export async function POST(_: Request, { params }: Context) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return Response.json({ detail: "Logbook not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/matches`, { method: "POST" });
}
