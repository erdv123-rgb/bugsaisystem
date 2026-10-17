import type { Metadata } from "next";
import DashboardShell from "@/components/DashboardShell";
import GeneralWeather from "@/components/GeneralWeather";
import ProjectHome from "@/components/ProjectHome";
import { loadDashboard } from "@/lib/dashboard";
import { loadMyProjects } from "@/lib/projects";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Site engineer dashboard" };

export default async function SiteEngineerDashboard() {
  const data = await loadDashboard("site-engineer");
  const result = await loadMyProjects();

  return (
    <DashboardShell
      className="dash-site-engineer"
      kicker="Site engineer dashboard"
      title="Your projects."
      intro="The projects you are assigned to."
      username={data.username}
      role={data.role}
    >
      <div className="md-stack">
        <GeneralWeather />
      </div>
      <ProjectHome access="projects" projects={result.ok ? result.projects : []} loadError={result.ok ? undefined : result.message} logbookUpload />
    </DashboardShell>
  );
}
