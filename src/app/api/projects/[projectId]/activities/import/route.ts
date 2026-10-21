import { proxyToBackend, TIMEOUTS, TIMEOUT_UPLOAD } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };

// Preview of the item table of the PERT-CPM baseline (or of a chosen .xlsx/.csv file sent as
// "file"). The backend allows only managers, saves nothing and never changes the stored file.
export async function POST(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return Response.json({ detail: "Project not found." }, { status: 404 });
  return proxyToBackend(
    `/api/v1/projects/${projectId}/activities/import`,
    { method: "POST", body: await request.formData() },
    { timeoutMs: TIMEOUTS.upload, timeoutMessage: TIMEOUT_UPLOAD },
  );
}
