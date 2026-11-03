import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; reportId: string }> };

// One saved report with every value placed on the form (read-only).
export async function GET(_: Request, { params }: Context) {
  const { projectId, reportId } = await params;
  if (!isUuid(projectId) || !isUuid(reportId)) return Response.json({ detail: "Report not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/monthly-reports/${reportId}`);
}

// Delete one saved report (managers only; the backend refuses everyone else). Contract changes stay.
export async function DELETE(_: Request, { params }: Context) {
  const { projectId, reportId } = await params;
  if (!isUuid(projectId) || !isUuid(reportId)) return Response.json({ detail: "Report not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/monthly-reports/${reportId}`, { method: "DELETE" });
}
