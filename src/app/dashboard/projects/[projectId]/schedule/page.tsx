import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import ActivityEditor from "@/components/ActivityEditor";
import DashboardShell from "@/components/DashboardShell";
import ScheduleImport from "@/components/ScheduleImport";
import { getSignedInUser } from "@/lib/dashboard";
import { isUuid } from "@/lib/ids";
import { canEditActivities } from "@/lib/project-activities";
import { pertCpmFileUrl } from "@/lib/project-detail";
import { loadProjectActivities, loadProjectDetail } from "@/lib/projects";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Schedule setup" };

// Schedule setup: a manager imports the project's schedule from the item table of the
// contractor's PERT-CPM Excel/CSV file, checks the read-only preview and saves it; once saved,
// the manager can edit the activities here (ActivityEditor). The project page itself only shows
// the schedule. Only managers are offered this page (others are sent back to the project) and the
// backend allows only managers to import or edit.
export default async function ScheduleSetupPage({ params }: { params: Promise<{ projectId: string }> }) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");

  const { projectId } = await params;
  if (!isUuid(projectId)) notFound();
  const project = await loadProjectDetail(projectId);
  if (project === "not-found") notFound();
  if ("error" in project) throw new Error(project.error);
  if (!canEditActivities(user.role)) redirect(`/dashboard/projects/${project.id}`);

  const saved = await loadProjectActivities(project.id);
  if ("error" in saved) throw new Error(saved.error);

  return (
    <DashboardShell className="dash-project" kicker="Schedule setup" title={project.name} intro={`${project.project_code} · ${project.location}`} username={user.username} role={user.role}>
      <div className="pd">
        <section className="pd-card" aria-label="Schedule setup">
          <div className="pd-card-head">
            <h2>{saved.activities.length ? "Re-import schedule" : "Set up schedule"}</h2>
            <Link className="pd-back" href={`/dashboard/projects/${project.id}?section=progress`}>
              <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M13 8H3M7.5 3.5 3 8l4.5 4.5" /></svg>
              Back to the project
            </Link>
          </div>
          {project.pert_cpm ? (
            <ScheduleImport
              projectId={project.id}
              baselineFilename={project.pert_cpm.filename}
              originalFileUrl={pertCpmFileUrl(project.id)}
              savedCount={saved.activities.length}
            />
          ) : (
            <p className="pd-card-empty">Upload the original PERT-CPM file for this project before importing its schedule.</p>
          )}
        </section>
        {saved.activities.length > 0 && <ActivityEditor projectId={project.id} activities={saved.activities} source={saved.source} />}
      </div>
    </DashboardShell>
  );
}
