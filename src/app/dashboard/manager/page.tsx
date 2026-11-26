import type { Metadata } from "next";
import Alerts from "@/components/Alerts";
import DashboardShell from "@/components/DashboardShell";
import ProjectHome from "@/components/ProjectHome";
import { loadDashboard } from "@/lib/dashboard";
import { loadAlerts } from "@/lib/feeds";
import { manilaToday } from "@/lib/local-date";
import { loadAllProjects, loadProgressByProject } from "@/lib/projects";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Manager dashboard" };

export default async function ManagerDashboard() {
  const data = await loadDashboard("manager");
  // Managers open every project, so their homepage lists all of them, not only memberships.
  const [result, alerts] = await Promise.all([loadAllProjects(), loadAlerts()]);
  const projects = result.ok ? result.projects : [];
  // Each project's progress as of today (the projects' local date, as the backend uses).
  const progress = await loadProgressByProject(projects, manilaToday());

  return (
    <DashboardShell
      className="dash-manager"
      kicker="Manager dashboard"
      title="Your projects."
      intro="Every project. Managers can open and manage all projects."
      username={data.username}
      role={data.role}
    >
      {/* Projects on the left, Alerts on the right (one column, Alerts first, on narrow screens). */}
      <div className="home-layout">
        <ProjectHome access="projects" projects={projects} loadError={result.ok ? undefined : result.message} progress={progress} />
        {/* Alerts for every project (the backend decides what each role sees). */}
        <div className="md-stack">
          <Alerts alerts={alerts.ok ? alerts.data.alerts : []} weatherUnavailable={alerts.ok ? alerts.data.weather_unavailable : []} error={alerts.ok ? undefined : alerts.message} />
        </div>
      </div>
    </DashboardShell>
  );
}
