import { proxyToBackend, TIMEOUT_UPLOAD, TIMEOUTS } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  let body: FormData;
  try {
    body = await request.formData();
  } catch {
    return Response.json({ detail: "Expected a multipart form upload." }, { status: 400 });
  }
  return proxyToBackend(
    "/api/v1/documents/ingest",
    { method: "POST", body },
    { timeoutMs: TIMEOUTS.upload, timeoutMessage: TIMEOUT_UPLOAD },
  );
}
