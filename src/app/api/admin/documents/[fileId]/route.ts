import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Admin only (enforced by the backend): delete any document.
export async function DELETE(_: Request, { params }: { params: Promise<{ fileId: string }> }) {
  const { fileId } = await params;
  return proxyToBackend(`/api/v1/admin/documents/${encodeURIComponent(fileId)}`, { method: "DELETE" });
}
