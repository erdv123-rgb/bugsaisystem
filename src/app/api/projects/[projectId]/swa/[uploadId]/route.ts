import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string; uploadId: string }> };

const notFound = () => Response.json({ detail: "SWA not found." }, { status: 404 });

// A saved SWA opened from the list: its figures, checks and the items read (managers only).
export async function GET(_: Request, { params }: Context) {
  const { projectId, uploadId } = await params;
  if (!isUuid(projectId) || !isUuid(uploadId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/swa/${uploadId}`);
}

// Delete an uploaded SWA (managers only): progress goes back to the earlier SWA or the site logs.
export async function DELETE(_: Request, { params }: Context) {
  const { projectId, uploadId } = await params;
  if (!isUuid(projectId) || !isUuid(uploadId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/swa/${uploadId}`, { method: "DELETE" });
}
