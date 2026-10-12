import type { Metadata } from "next";
import DashboardShell from "@/components/DashboardShell";
import ProjectHome from "@/components/ProjectHome";
import { loadDashboard } from "@/lib/dashboard";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Account pending approval" };

// Signed in, but no role yet. Users with a role are redirected to their own dashboard.
// Pending users have no project access (the project APIs refuse them), so no projects are
// requested: the homepage is shown with its no-access state.
export default async function PendingPage() {
  const data = await loadDashboard("pending");

  return (
    <DashboardShell
      className="dash-pending"
      kicker="Account pending approval"
      title="Your projects."
      intro="An administrator still needs to assign your role before you can work on projects."
      username={data.username}
      role={data.role}
    >
      <ProjectHome access="none" />
    </DashboardShell>
  );
}
