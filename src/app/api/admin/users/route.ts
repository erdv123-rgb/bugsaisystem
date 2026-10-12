import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Admin only (enforced by the backend from the signed-in user's database role).
export async function GET() {
  return proxyToBackend("/api/v1/admin/users");
}
