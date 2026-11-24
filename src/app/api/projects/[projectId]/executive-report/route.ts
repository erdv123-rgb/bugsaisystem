import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ projectId: string }> };
const notFound = () => Response.json({ detail: "Project not found." }, { status: 404 });
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

// The project's Executive Report as of a date (managers only; built by code on the backend, with
// the actual % from the SWA), addressed like the memoranda. Only a YYYY-MM-DD date and a contractor's
// id are forwarded.
export async function GET(request: Request, { params }: Context) {
  const { projectId } = await params;
  if (!isUuid(projectId)) return notFound();
  const search = new URL(request.url).searchParams;
  const asOf = search.get("as_of") ?? "", recipient = search.get("recipient_id") ?? "";
  const query = new URLSearchParams();
  if (ISO_DATE.test(asOf)) query.set("as_of", asOf);
  if (isUuid(recipient)) query.set("recipient_id", recipient);
  const text = query.toString();
  return proxyToBackend(`/api/v1/projects/${projectId}/executive-report${text ? `?${text}` : ""}`);
}
