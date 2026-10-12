import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// Address search for the project's map (OpenStreetMap Nominatim through the backend, which
// keeps to its usage policy). Only suggestions: nothing is saved here.
export async function GET(request: Request, { params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return Response.json({ detail: "Project not found." }, { status: 404 });
  const query = new URL(request.url).searchParams.get("q");
  const search = query === null ? "" : `?${new URLSearchParams({ q: query.slice(0, 300) })}`;
  return proxyToBackend(`/api/v1/projects/${projectId}/geocode${search}`, {}, { timeoutMs: 20_000 });
}
