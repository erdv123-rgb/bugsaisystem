import { proxyToBackend, TIMEOUTS } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };
const notFound = () => Response.json({ detail: "Project not found." }, { status: 404 });
const OCR_TIMEOUT = "Reading the scan is taking longer than expected. Reload the logbook list in a few minutes before uploading it again.";

// The project's Daily Logbooks (the backend decides who may see them).
export async function GET(_: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/logbooks`);
}

// Upload a scanned logbook sheet: the backend allows only the project's member site engineers,
// has the AI read the scan, and saves nothing unless the reading succeeds.
export async function POST(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(
    `/api/v1/projects/${projectId}/logbooks`,
    { method: "POST", body: await request.formData() },
    { timeoutMs: TIMEOUTS.upload, timeoutMessage: OCR_TIMEOUT },
  );
}
