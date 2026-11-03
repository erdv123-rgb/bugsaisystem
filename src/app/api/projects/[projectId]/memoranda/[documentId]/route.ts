import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; documentId: string }> };
const notFound = () => Response.json({ detail: "Document not found." }, { status: 404 });

// One memorandum (the page polls it while it is being generated).
export async function GET(_: Request, { params }: Context) {
  const { projectId, documentId } = await params;
  if (!isUuid(projectId) || !isUuid(documentId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/memoranda/${documentId}`);
}

// The manager's edits of a draft (subject, text, recipient).
export async function PATCH(request: Request, { params }: Context) {
  const { projectId, documentId } = await params;
  if (!isUuid(projectId) || !isUuid(documentId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/memoranda/${documentId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}

// Delete a draft, failed or sent memorandum (a sent one with its letter and notification).
export async function DELETE(_: Request, { params }: Context) {
  const { projectId, documentId } = await params;
  if (!isUuid(projectId) || !isUuid(documentId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/memoranda/${documentId}`, { method: "DELETE" });
}
