import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// Record the review decision for a revision (the backend allows managers and the project's
// site engineers, once per revision).
export async function POST(request: Request, { params }: { params: Promise<{ projectId: string; revisionId: string }> }) {
  const { projectId, revisionId } = await params;
  if (!isUuid(projectId) || !isUuid(revisionId)) return Response.json({ detail: "Revision not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/pert-cpm/revisions/${revisionId}/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
