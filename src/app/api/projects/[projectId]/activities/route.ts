import { proxyToBackend, TIMEOUTS, TIMEOUT_UPLOAD } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };
const notFound = () => Response.json({ detail: "Project not found." }, { status: 404 });

// The project's PERT-CPM activities (the backend decides who may see them).
export async function GET(_: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/activities`);
}

// Save the imported schedule: the preview's import_hash and, for a chosen file, the same file
// again. The backend allows only managers, reads the file again and refuses typed activities.
export async function PUT(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(
    `/api/v1/projects/${projectId}/activities`,
    { method: "PUT", body: await request.formData() },
    { timeoutMs: TIMEOUTS.upload, timeoutMessage: TIMEOUT_UPLOAD },
  );
}
