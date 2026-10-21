import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import ActivityEditor from "@/components/ActivityEditor";
import DashboardShell from "@/components/DashboardShell";
import { getSignedInUser } from "@/lib/dashboard";
import { isUuid } from "@/lib/ids";
import { canEditActivities, rowsFromSaved } from "@/lib/project-activities";
import { pertCpmFileUrl } from "@/lib/project-detail";
import { loadProjectActivities, loadProjectDetail } from "@/lib/projects";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Schedule setup" };

// Schedule setup: a manager enters or edits the project's PERT-CPM activities from the
// contractor's verified schedule. The project page itself only shows them. Only managers are
// offered this page; the backend also requires the original PERT-CPM file to be uploaded, and
// it validates and schedules every save.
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
            <h2>{saved.activities.length ? "Edit schedule" : "Set up schedule"}</h2>
            <Link href={`/dashboard/projects/${project.id}`}>Back to the project</Link>
          </div>
          {project.pert_cpm ? (
            <ActivityEditor
              projectId={project.id}
              projectStart={project.start_date}
              projectEnd={project.end_date}
              initialRows={rowsFromSaved(saved.activities)}
              originalFileUrl={pertCpmFileUrl(project.id)}
              baselineFilename={project.pert_cpm.filename}
            />
          ) : (
            <p className="pd-card-empty">Upload the original PERT-CPM file for this project before setting up its schedule.</p>
          )}
        </section>
      </div>
    </DashboardShell>
  );
}
