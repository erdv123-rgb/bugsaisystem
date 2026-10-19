import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import ProjectAssignment from "@/components/ProjectAssignment";
import { getSignedInUser } from "@/lib/dashboard";
import { assignmentAccess } from "@/lib/project-assignment";
import { canUploadPertCpm } from "@/lib/pert-cpm-upload";
import { canDeleteProjects, deletedMessage } from "@/lib/project-deletion";
import { canEditProjectLocation } from "@/lib/project-location";
import { loadAllProjects, loadMyProjects } from "@/lib/projects";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Project assignment" };

// Project assignment / management. Admins and managers see every project and may create
// projects; site engineers see their own projects. Contractors and pending users have no
// assignment controls. The backend checks every request again, whatever this page shows.
export default async function ProjectAssignmentPage({ searchParams }: { searchParams: Promise<{ [key: string]: string | string[] | undefined }> }) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");
  const access = assignmentAccess(user.role);

  if (access === "none") {
    return (
      <DashboardShell className="dash-projects" kicker="Projects" title="Project assignment." intro="Project members are managed by administrators, managers and site engineers." username={user.username} role={user.role}>
        <section className="workspace" aria-label="No access">
          <div className="panel">
            <h2>No assignment access</h2>
            <p>Your projects and the PERT-CPM upload are on your <Link href="/dashboard">homepage</Link>.</p>
          </div>
        </section>
      </DashboardShell>
    );
  }

  const result = access === "all" ? await loadAllProjects() : await loadMyProjects();
  // After a manager deleted a project: "Project <code> was deleted."
  const deleted = (await searchParams).deleted;
  const message = deletedMessage(deleted);
  return (
    <DashboardShell
      className="dash-projects"
      kicker="Projects"
      title="Project assignment."
      intro={access === "all" ? "Create projects and choose who works on each one." : "Manage the members of the projects you are assigned to."}
      username={user.username}
      role={user.role}
    >
      {message && <p className="assign-notice assign-notice--success" role="status">{message}</p>}
      {/* Remounted after a deletion, so the deleted project leaves the list. */}
      <ProjectAssignment
        key={message ? String(deleted) : "projects"}
        access={access}
        username={user.username}
        initialProjects={result.ok ? result.projects : []}
        loadError={result.ok ? undefined : result.message}
        canDelete={canDeleteProjects(user.role)}
        canUploadPertCpm={canUploadPertCpm(user.role)}
        canSetLocation={canEditProjectLocation(user.role)}
      />
    </DashboardShell>
  );
}
