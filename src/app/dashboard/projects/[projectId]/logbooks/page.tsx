import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import ProjectLogbooks from "@/components/ProjectLogbooks";
import { getSignedInUser } from "@/lib/dashboard";
import { canEditLogbooks } from "@/lib/daily-logbooks";
import { isUuid } from "@/lib/ids";
import { manilaToday } from "@/lib/local-date";
import { loadProjectDetail, loadProjectLogbooks } from "@/lib/projects";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Daily logbooks" };

// The project's Daily Construction Logbook Sheets. Everyone who can open the project sees the
// list; only site engineers are offered the upload (the backend also requires membership).
export default async function ProjectLogbooksPage({ params }: { params: Promise<{ projectId: string }> }) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");

  const { projectId } = await params;
  if (!isUuid(projectId)) notFound();
  const project = await loadProjectDetail(projectId);
  if (project === "not-found") notFound();
  if ("error" in project) throw new Error(project.error);

  const logbooks = await loadProjectLogbooks(project.id);
  const today = manilaToday(); // the projects' local date (no logbook from a later date)

  return (
    <DashboardShell className="dash-project" kicker="Daily logbooks" title={project.name} intro={`${project.project_code} · ${project.location}`} username={user.username} role={user.role}>
      <div className="pd">
        <p className="pd-card-note"><Link href={`/dashboard/projects/${project.id}`}>Back to the project</Link></p>
        <ProjectLogbooks
          projectId={project.id}
          logbooks={logbooks.ok ? logbooks.logbooks : []}
          canUpload={canEditLogbooks(user.role)}
          today={today}
          error={logbooks.ok ? undefined : logbooks.message}
        />
      </div>
    </DashboardShell>
  );
}
