import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Admin only (enforced by the backend): metadata of every document.
export async function GET() {
  return proxyToBackend("/api/v1/admin/documents");
}
