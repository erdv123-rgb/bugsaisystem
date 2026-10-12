import { proxyToBackend, TIMEOUTS, TIMEOUT_UPLOAD } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };
const notFound = () => Response.json({ detail: "Project not found." }, { status: 404 });

// The project's revised PERT-CPM files and their reviews.
export async function GET(_: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/pert-cpm/revisions`);
}

// Upload a revised PERT-CPM (the backend allows only the project's member contractor and
// stores the file unchanged as a new file; the baseline is never replaced).
export async function POST(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(
    `/api/v1/projects/${projectId}/pert-cpm/revisions`,
    { method: "POST", body: await request.formData() },
    { timeoutMs: TIMEOUTS.upload, timeoutMessage: TIMEOUT_UPLOAD },
  );
}
