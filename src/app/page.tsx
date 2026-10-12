import { redirect } from "next/navigation";
import LoginView from "@/components/LoginView";
import { getSignedInRole } from "@/lib/dashboard";
import { dashboardPathFor } from "@/lib/roles";

export const dynamic = "force-dynamic";

// Sign-in page. A signed-in user goes straight to the dashboard of their database role.
export default async function HomePage() {
  const role = await getSignedInRole();
  if (role) redirect(dashboardPathFor(role));
  return <LoginView />;
}
