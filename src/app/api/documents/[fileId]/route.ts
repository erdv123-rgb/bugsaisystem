import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Delete one of the signed-in user's own documents (ownership enforced by the backend).
export async function DELETE(_: Request, { params }: { params: Promise<{ fileId: string }> }) {
  const { fileId } = await params;
  return proxyToBackend(`/api/v1/documents/${encodeURIComponent(fileId)}`, { method: "DELETE" });
}
