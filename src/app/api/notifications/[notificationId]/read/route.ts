import { proxyToBackend } from "@/lib/backend";
import { isUuid } from "@/lib/ids";

export const dynamic = "force-dynamic";

// Mark one of the signed-in contractor's notifications as read (the backend allows only the
// recipient contractor).
export async function POST(_: Request, { params }: { params: Promise<{ notificationId: string }> }) {
  const { notificationId } = await params;
  if (!isUuid(notificationId)) return Response.json({ detail: "Notification not found." }, { status: 404 });
  return proxyToBackend(`/api/v1/notifications/${notificationId}/read`, { method: "POST" });
}
