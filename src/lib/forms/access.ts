// Server-side only: the form previews are for signed-in users with an assigned role.
// The role comes from the backend (database), as on the dashboards.
import { redirect } from "next/navigation";
import { getSignedInRole } from "../dashboard";

export async function requireFormViewer(): Promise<string> {
  const role = await getSignedInRole();
  if (!role) redirect("/");
  if (role === "pending") redirect("/dashboard/pending");
  return role;
}
