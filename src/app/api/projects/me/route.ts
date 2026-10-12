import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// The projects the signed-in user is a member of.
export async function GET() {
  return proxyToBackend("/api/v1/projects/me");
}
