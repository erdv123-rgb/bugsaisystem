import { proxyToBackend, TIMEOUT_UPLOAD, TIMEOUTS } from "@/lib/backend";

export const dynamic = "force-dynamic";

// A manager creates a project together with its PERT-CPM and the basic project details.
// The backend checks the role, validates the details and the file, creates the project and
// stores the original file as the baseline.
export async function POST(request: Request) {
  let body: FormData;
  try {
    body = await request.formData();
  } catch {
    return Response.json({ detail: "Expected a multipart form upload." }, { status: 400 });
  }
  return proxyToBackend("/api/v1/projects/pert-cpm", { method: "POST", body }, { timeoutMs: TIMEOUTS.upload, timeoutMessage: TIMEOUT_UPLOAD });
}
