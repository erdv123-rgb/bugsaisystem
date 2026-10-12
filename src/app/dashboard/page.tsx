import { redirect } from "next/navigation";
import { getSignedInRole } from "@/lib/dashboard";
import { dashboardPathFor } from "@/lib/roles";

export const dynamic = "force-dynamic";

// /dashboard: send the user to the dashboard of their database role.
export default async function DashboardIndex() {
  const role = await getSignedInRole();
  redirect(role ? dashboardPathFor(role) : "/");
}
