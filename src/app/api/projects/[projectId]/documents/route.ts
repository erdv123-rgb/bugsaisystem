import { proxyToBackend, TIMEOUT_UPLOAD, TIMEOUTS } from "@/lib/backend";

export const dynamic = "force-dynamic";

const PROJECT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// Upload a project document (the contractor's PERT-CPM). The backend checks the role and
// that the signed-in user is a member of the project, and stores the original file.
export async function POST(request: Request, { params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  if (!PROJECT_ID.test(projectId)) {
    return Response.json({ detail: "Project not found." }, { status: 404 });
  }
  let body: FormData;
  try {
    body = await request.formData();
  } catch {
    return Response.json({ detail: "Expected a multipart form upload." }, { status: 400 });
  }
  return proxyToBackend(
    `/api/v1/projects/${projectId}/documents`,
    { method: "POST", body },
    { timeoutMs: TIMEOUTS.upload, timeoutMessage: TIMEOUT_UPLOAD },
  );
}
