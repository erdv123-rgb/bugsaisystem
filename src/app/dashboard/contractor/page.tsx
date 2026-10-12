import type { Metadata } from "next";
import ContractorNotifications from "@/components/ContractorNotifications";
import DashboardShell from "@/components/DashboardShell";
import GeneralWeather from "@/components/GeneralWeather";
import PertCpmUpload from "@/components/PertCpmUpload";
import ProjectHome from "@/components/ProjectHome";
import { loadDashboard } from "@/lib/dashboard";
import { loadContractorNotifications } from "@/lib/feeds";
import { loadMyProjects } from "@/lib/projects";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Contractor dashboard" };

export default async function ContractorDashboard() {
  const data = await loadDashboard("contractor");
  const [result, notifications] = await Promise.all([loadMyProjects(), loadContractorNotifications()]);

  return (
    <DashboardShell
      className="dash-contractor"
      kicker="Contractor dashboard"
      title="Your projects."
      intro="The projects you are assigned to."
      username={data.username}
      role={data.role}
    >
      {/* Notifications are the contractor's own letters (the backend refuses every other role). */}
      <div className="md-stack">
        <ContractorNotifications initial={notifications.ok ? notifications.data.notifications : []} error={notifications.ok ? undefined : notifications.message} />
        <GeneralWeather />
      </div>
      {/* The contractor starts a project by uploading its PERT-CPM (contractor homepage only). */}
      <PertCpmUpload />
      <ProjectHome access="projects" projects={result.ok ? result.projects : []} loadError={result.ok ? undefined : result.message} />
    </DashboardShell>
  );
}
