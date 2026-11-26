import { proxyToBackend, TIMEOUTS, TIMEOUT_UPLOAD } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };

// Read and check an SWA (Excel) against the PERT-CPM and the site logs; nothing is saved (managers only).
export async function POST(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return Response.json({ detail: "Project not found." }, { status: 404 });
  return proxyToBackend(
    `/api/v1/projects/${projectId}/swa/preview`,
    { method: "POST", body: await request.formData() },
    { timeoutMs: TIMEOUTS.upload, timeoutMessage: TIMEOUT_UPLOAD },
  );
}
