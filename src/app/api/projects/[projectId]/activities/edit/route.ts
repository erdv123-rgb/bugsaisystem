import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };
const notFound = () => Response.json({ detail: "Project not found." }, { status: 404 });

// Save the schedule the manager edited on Schedule setup (the whole activity list as JSON). The
// backend allows only managers and rebuilds the planned dates.
export async function PUT(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/activities/edit`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
