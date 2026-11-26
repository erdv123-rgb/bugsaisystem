import { proxyFileFromBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// The uploaded SWA's original Excel file, byte for byte (downloaded; managers only).
export async function GET(_: Request, { params }: { params: Promise<{ projectId: string; uploadId: string }> }) {
  const { projectId, uploadId } = await params;
  if (!isUuid(projectId) || !isUuid(uploadId)) return Response.json({ detail: "SWA not found." }, { status: 404 });
  return proxyFileFromBackend(`/api/v1/projects/${projectId}/swa/${uploadId}/file`);
}
