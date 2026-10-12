import { proxyFileFromBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// The project's original PERT-CPM file (the backend checks that the user may see the project).
export async function GET(_: Request, { params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return Response.json({ detail: "Project not found." }, { status: 404 });
  return proxyFileFromBackend(`/api/v1/projects/${projectId}/pert-cpm/file`);
}
