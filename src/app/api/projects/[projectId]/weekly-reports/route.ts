import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };
const notFound = () => Response.json({ detail: "Project not found." }, { status: 404 });

// The project's saved Weekly Accomplishment Reports (the backend allows the manager and the
// project's site engineer and contractor members).
export async function GET(_: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/weekly-reports`);
}

// Generate and save the report of a week (managers only).
export async function POST(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  return proxyToBackend(`/api/v1/projects/${projectId}/weekly-reports`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
