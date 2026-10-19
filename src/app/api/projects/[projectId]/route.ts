import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };

// Delete the project and ALL its data (managers only; the backend checks the role and deletes
// everything in one transaction).
export async function DELETE(_: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return Response.json({ detail: "Project not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}`, { method: "DELETE" });
}
