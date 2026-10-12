import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// Save the project location placed on the map (the backend decides who may set it).
export async function PATCH(request: Request, { params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return Response.json({ detail: "Project not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/location`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
