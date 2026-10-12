import { proxyToBackend, TIMEOUTS } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// Generate AI construction recommendations for the project (the backend decides who may ask
// and builds them from the project's own data; nothing is saved or changed).
export async function POST(_: Request, { params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return Response.json({ detail: "Project not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/projects/${projectId}/recommendations`, { method: "POST" }, {
    timeoutMs: TIMEOUTS.query,
    timeoutMessage: "Generating recommendations took too long. Please try again.",
  });
}
