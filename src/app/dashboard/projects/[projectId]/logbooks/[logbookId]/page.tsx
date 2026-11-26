import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import LogbookActivityLinks from "@/components/LogbookActivityLinks";
import LogbookReview from "@/components/LogbookReview";
import { getSignedInUser } from "@/lib/dashboard";
import { canOpenProjects } from "@/lib/roles";
import { canEditLogbooks, canViewLogbooks, logbookFormProject, logbooksPagePath } from "@/lib/daily-logbooks";
import { isUuid } from "@/lib/ids";
import { canRecordProgress } from "@/lib/progress";
import { loadLogbook, loadLogbookLinks, loadProjectDetail } from "@/lib/projects";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Daily logbook" };

// One Daily Logbook: the original scan beside the values read from it, and the official form.
// Site engineers review and verify; admins and managers only view. Contractors see no logbooks
// (sent back to the project page; the backend refuses them too).
export default async function LogbookPage({ params }: { params: Promise<{ projectId: string; logbookId: string }> }) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");
  if (!canOpenProjects(user.role)) redirect("/dashboard"); // the admin: accounts and security only

  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) notFound();
  if (!canViewLogbooks(user.role)) redirect(`/dashboard/projects/${projectId}`);
  const project = await loadProjectDetail(projectId);
  if (project === "not-found") notFound();
  if ("error" in project) throw new Error(project.error);
  const logbook = await loadLogbook(project.id, logbookId);
  if (logbook === "not-found") notFound();
  if ("error" in logbook) throw new Error(logbook.error);
  // Only a verified logbook is linked to the PERT-CPM (the backend refuses the others).
  const links = logbook.status === "verified" ? await loadLogbookLinks(project.id, logbook.id) : null;

  return (
    <DashboardShell className="dash-project" kicker="Daily logbook" title={project.name} intro={`${project.project_code} · ${project.location}`} username={user.username} role={user.role}>
      <div className="pd">
        <div className="pd-back-row">
          <Link className="pd-back" href={logbooksPagePath(project.id)}>
            <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M13 8H3M7.5 3.5 3 8l4.5 4.5" /></svg>
            Back to the daily logbooks
          </Link>
        </div>
        <LogbookReview projectId={project.id} project={logbookFormProject(project)} logbook={logbook} canEdit={canEditLogbooks(user.role)} />
        {links && ("error" in links
          ? <p className="pd-card-empty">{links.error}</p>
          : <LogbookActivityLinks projectId={project.id} initial={links} canEdit={canRecordProgress(user.role)} />)}
      </div>
    </DashboardShell>
  );
}
