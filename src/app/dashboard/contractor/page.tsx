import type { Metadata } from "next";
import Alerts from "@/components/Alerts";
import ContractorNotifications from "@/components/ContractorNotifications";
import DashboardShell from "@/components/DashboardShell";
import ProjectHome from "@/components/ProjectHome";
import { loadDashboard } from "@/lib/dashboard";
import { loadAlerts, loadContractorNotifications } from "@/lib/feeds";
import { manilaToday } from "@/lib/local-date";
import { loadMyProjects, loadProgressByProject } from "@/lib/projects";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Contractor dashboard" };

// View only: the contractor's projects with their status and progress, the Alerts (conditions
// now) and their notifications (the history). Contractors upload, create, edit and link
// nothing (the backend refuses them).
export default async function ContractorDashboard() {
  const data = await loadDashboard("contractor");
  const [result, notifications, alerts] = await Promise.all([loadMyProjects(), loadContractorNotifications(), loadAlerts()]);
  // Each project's progress as of today (the projects' local date, as the backend uses).
  const today = manilaToday();
  const projects = result.ok ? result.projects : [];
  const progress = await loadProgressByProject(projects, today);

  return (
    <DashboardShell
      className="dash-contractor"
      kicker="Contractor dashboard"
      title="Your projects."
      intro="The projects you are a member of, with their progress. Open a project to see its PERT-CPM schedule, progress and weather."
      username={data.username}
      role={data.role}
    >
      {/* Projects on the left, Alerts and notifications on the right (one column, Alerts first, on narrow screens). */}
      <div className="home-layout">
        <ProjectHome access="projects" projects={projects} loadError={result.ok ? undefined : result.message} progress={progress} />
        {/* Alerts for the contractor's projects; notifications are the contractor's own (the backend refuses every other role). */}
        <div className="md-stack">
          <Alerts alerts={alerts.ok ? alerts.data.alerts : []} weatherUnavailable={alerts.ok ? alerts.data.weather_unavailable : []} error={alerts.ok ? undefined : alerts.message} />
          <ContractorNotifications initial={notifications.ok ? notifications.data.notifications : []} error={notifications.ok ? undefined : notifications.message} />
        </div>
      </div>
    </DashboardShell>
  );
}
