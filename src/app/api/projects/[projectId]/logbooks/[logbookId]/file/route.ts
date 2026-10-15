import { proxyFileFromBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// The original logbook scan, byte for byte (for anyone who may open the project).
export async function GET(_: Request, { params }: { params: Promise<{ projectId: string; logbookId: string }> }) {
  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) return Response.json({ detail: "Logbook not found." }, { status: 404 });
  return proxyFileFromBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/file`);
}
