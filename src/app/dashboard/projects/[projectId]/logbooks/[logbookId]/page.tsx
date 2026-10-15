import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import LogbookReview from "@/components/LogbookReview";
import { getSignedInUser } from "@/lib/dashboard";
import { canEditLogbooks, logbookFormProject, logbooksPagePath } from "@/lib/daily-logbooks";
import { isUuid } from "@/lib/ids";
import { loadLogbook, loadProjectDetail } from "@/lib/projects";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Daily logbook" };

// One Daily Logbook: the original scan beside the values read from it, and the official form.
// Site engineers review and verify; everyone else who can open the project only views.
export default async function LogbookPage({ params }: { params: Promise<{ projectId: string; logbookId: string }> }) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");

  const { projectId, logbookId } = await params;
  if (!isUuid(projectId) || !isUuid(logbookId)) notFound();
  const project = await loadProjectDetail(projectId);
  if (project === "not-found") notFound();
  if ("error" in project) throw new Error(project.error);
  const logbook = await loadLogbook(project.id, logbookId);
  if (logbook === "not-found") notFound();
  if ("error" in logbook) throw new Error(logbook.error);

  return (
    <DashboardShell className="dash-project" kicker="Daily logbook" title={project.name} intro={`${project.project_code} · ${project.location}`} username={user.username} role={user.role}>
      <div className="pd">
        <p className="pd-card-note"><Link href={logbooksPagePath(project.id)}>Back to the daily logbooks</Link></p>
        <LogbookReview projectId={project.id} project={logbookFormProject(project)} logbook={logbook} canEdit={canEditLogbooks(user.role)} />
      </div>
    </DashboardShell>
  );
}
