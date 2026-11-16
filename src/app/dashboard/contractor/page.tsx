import type { Metadata } from "next";
import Alerts from "@/components/Alerts";
import ContractorNotifications from "@/components/ContractorNotifications";
import DashboardShell from "@/components/DashboardShell";
import ProjectHome from "@/components/ProjectHome";
import { loadDashboard } from "@/lib/dashboard";
import { loadAlerts, loadContractorNotifications } from "@/lib/feeds";
import { manilaToday } from "@/lib/local-date";
import { loadMyProjects, loadProjectProgress } from "@/lib/projects";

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
  const progress = Object.fromEntries(
    await Promise.all(projects.map(async (project) => [project.id, await loadProjectProgress(project.id, today)] as const)),
  );

  return (
    <DashboardShell
      className="dash-contractor"
      kicker="Contractor dashboard"
      title="Your projects."
      intro="The projects you are a member of, with their progress. Open a project to see its PERT-CPM schedule, progress and weather."
      username={data.username}
      role={data.role}
    >
      {/* Alerts for the contractor's projects; notifications are the contractor's own (the backend refuses every other role). */}
      <div className="md-stack">
        <Alerts alerts={alerts.ok ? alerts.data.alerts : []} weatherUnavailable={alerts.ok ? alerts.data.weather_unavailable : []} error={alerts.ok ? undefined : alerts.message} />
        <ContractorNotifications initial={notifications.ok ? notifications.data.notifications : []} error={notifications.ok ? undefined : notifications.message} />      </div>
      <ProjectHome access="projects" projects={projects} loadError={result.ok ? undefined : result.message} progress={progress} />
    </DashboardShell>
  );
}
