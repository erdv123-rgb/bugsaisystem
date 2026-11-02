import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; documentId: string }> };

// Send the draft to a contractor member as a project letter (it notifies only that contractor).
export async function POST(request: Request, { params }: Context) {
  const { projectId, documentId } = await params;
  if (!isUuid(projectId) || !isUuid(documentId)) return Response.json({ detail: "Document not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/memoranda/${documentId}/send`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
