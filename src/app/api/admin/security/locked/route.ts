import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Admin only (enforced by the backend): accounts locked after too many wrong passwords.
export async function GET() {
  return proxyToBackend("/api/v1/admin/security/locked");
}
