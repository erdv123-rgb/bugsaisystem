import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import ProjectLogbooks from "@/components/ProjectLogbooks";
import { getSignedInUser } from "@/lib/dashboard";
import { canOpenProjects } from "@/lib/roles";
import { canEditLogbooks, canViewLogbooks } from "@/lib/daily-logbooks";
import { isUuid } from "@/lib/ids";
import { manilaToday } from "@/lib/local-date";
import { loadProjectDetail, loadProjectLogbooks } from "@/lib/projects";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Daily logbooks" };

// The project's Daily Construction Logbook Sheets. Admins, managers and site engineers who can
// open the project see the list (contractors are sent back to the project page; the backend
// refuses them too); only site engineers are offered the upload (the backend also requires
// membership).
export default async function ProjectLogbooksPage({ params }: { params: Promise<{ projectId: string }> }) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");
  if (!canOpenProjects(user.role)) redirect("/dashboard"); // the admin: accounts and security only

  const { projectId } = await params;
  if (!isUuid(projectId)) notFound();
  if (!canViewLogbooks(user.role)) redirect(`/dashboard/projects/${projectId}`);
  const project = await loadProjectDetail(projectId);
  if (project === "not-found") notFound();
  if ("error" in project) throw new Error(project.error);

  const logbooks = await loadProjectLogbooks(project.id);
  const today = manilaToday(); // the projects' local date (no logbook from a later date)

  return (
    <DashboardShell className="dash-project" kicker="Daily logbooks" title={project.name} intro={`${project.project_code} · ${project.location}`} username={user.username} role={user.role}>
      <div className="pd">
        <div className="pd-back-row">
          <Link className="pd-back" href={`/dashboard/projects/${project.id}?section=site-logs`}>
            <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M13 8H3M7.5 3.5 3 8l4.5 4.5" /></svg>
            Back to the project
          </Link>
        </div>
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
