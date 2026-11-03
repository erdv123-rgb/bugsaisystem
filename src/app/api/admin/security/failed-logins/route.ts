import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Admin only (enforced by the backend): recent failed sign-ins, counted per account and per IP.
export async function GET() {
  return proxyToBackend("/api/v1/admin/security/failed-logins");
}
