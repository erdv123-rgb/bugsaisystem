import { proxyFileFromBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// A revised PERT-CPM file, byte for byte (for anyone who may open the project).
export async function GET(_: Request, { params }: { params: Promise<{ projectId: string; revisionId: string }> }) {
  const { projectId, revisionId } = await params;
  if (!isUuid(projectId) || !isUuid(revisionId)) return Response.json({ detail: "Revision not found." }, { status: 404 });
  return proxyFileFromBackend(`/api/v1/projects/${projectId}/pert-cpm/revisions/${revisionId}/file`);
}
