import { proxyToBackend, TIMEOUTS, TIMEOUT_UPLOAD } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };
const notFound = () => Response.json({ detail: "Project not found." }, { status: 404 });

// The SWAs the manager uploaded (Excel); progress takes the latest as the official actual.
export async function GET(_: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/swa`);
}

// Save the previewed SWA: the file again, its file_hash and the reporting date (managers only).
export async function POST(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(
    `/api/v1/projects/${projectId}/swa`,
    { method: "POST", body: await request.formData() },
    { timeoutMs: TIMEOUTS.upload, timeoutMessage: TIMEOUT_UPLOAD },
  );
}
