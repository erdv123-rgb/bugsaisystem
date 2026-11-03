import { auditQuery } from "@/lib/admin-security";
import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Admin only (enforced by the backend): the audit log; only the known filters are passed on.
export async function GET(request: Request) {
  return proxyToBackend(`/api/v1/admin/audit${auditQuery(new URL(request.url).searchParams)}`);
}
