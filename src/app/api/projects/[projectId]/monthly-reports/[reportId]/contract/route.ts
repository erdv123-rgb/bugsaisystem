import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; reportId: string }> };

// The contract values entered on the report's statement (managers only): saved as a new contract
// change and the report's statement computed again.
export async function PUT(request: Request, { params }: Context) {
  const { projectId, reportId } = await params;
  if (!isUuid(projectId) || !isUuid(reportId)) return Response.json({ detail: "Report not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/monthly-reports/${reportId}/contract`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
