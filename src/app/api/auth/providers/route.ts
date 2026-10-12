import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Which sign-in methods are available (used to show "Continue with Google").
export async function GET() {
  return proxyToBackend("/api/v1/auth/providers", {}, { auth: false });
}
