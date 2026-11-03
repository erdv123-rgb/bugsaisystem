import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Admin only (enforced by the backend): the active sessions.
export async function GET() {
  return proxyToBackend("/api/v1/admin/sessions");
}
