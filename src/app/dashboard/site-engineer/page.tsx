import type { Metadata } from "next";
import Alerts from "@/components/Alerts";
import DashboardShell from "@/components/DashboardShell";
import ProjectHome from "@/components/ProjectHome";
import { loadDashboard } from "@/lib/dashboard";
import { loadAlerts } from "@/lib/feeds";
import { loadMyProjects } from "@/lib/projects";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Site engineer dashboard" };

export default async function SiteEngineerDashboard() {
  const data = await loadDashboard("site-engineer");
  const [result, alerts] = await Promise.all([loadMyProjects(), loadAlerts()]);

  return (
    <DashboardShell
      className="dash-site-engineer"
      kicker="Site engineer dashboard"
      title="Your projects."
      intro="The projects you are assigned to."
      username={data.username}
      role={data.role}
    >
      {/* Alerts for the projects the site engineer is assigned to. */}
      <div className="md-stack">
        <Alerts alerts={alerts.ok ? alerts.data.alerts : []} weatherUnavailable={alerts.ok ? alerts.data.weather_unavailable : []} error={alerts.ok ? undefined : alerts.message} />
      </div>
      <ProjectHome access="projects" projects={result.ok ? result.projects : []} loadError={result.ok ? undefined : result.message} logbookUpload />
    </DashboardShell>
  );
}
