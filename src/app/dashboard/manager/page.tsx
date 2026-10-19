import type { Metadata } from "next";
import DashboardShell from "@/components/DashboardShell";
import GeneralWeather from "@/components/GeneralWeather";
import ManagerAlerts from "@/components/ManagerAlerts";
import ProjectHome from "@/components/ProjectHome";
import { loadDashboard } from "@/lib/dashboard";
import { loadManagerAlerts } from "@/lib/feeds";
import { loadAllProjects } from "@/lib/projects";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Manager dashboard" };

export default async function ManagerDashboard() {
  const data = await loadDashboard("manager");
  // Managers open every project, so their homepage lists all of them, not only memberships.
  const [result, alerts] = await Promise.all([loadAllProjects(), loadManagerAlerts()]);

  return (
    <DashboardShell
      className="dash-manager"
      kicker="Manager dashboard"
      title="Your projects."
      intro="Every project. Managers can open and manage all projects."
      username={data.username}
      role={data.role}
    >
      {/* Alerts are the manager's only (the backend refuses every other role). */}
      <div className="md-stack">
        <ManagerAlerts alerts={alerts.ok ? alerts.data : []} error={alerts.ok ? undefined : alerts.message} />
        <GeneralWeather />
      </div>
      <ProjectHome access="projects" projects={result.ok ? result.projects : []} loadError={result.ok ? undefined : result.message} />
    </DashboardShell>
  );
}
