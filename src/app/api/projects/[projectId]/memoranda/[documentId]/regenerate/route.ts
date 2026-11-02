import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; documentId: string }> };

// Generate a draft again in the background (the new draft replaces it, edits included).
export async function POST(_: Request, { params }: Context) {
  const { projectId, documentId } = await params;
  if (!isUuid(projectId) || !isUuid(documentId)) return Response.json({ detail: "Document not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/memoranda/${documentId}/regenerate`, { method: "POST" });
}
