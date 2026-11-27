import type { ReactNode } from "react";
import ProjectSidebar from "@/components/ProjectSidebar";
import { getSignedInUser } from "@/lib/dashboard";
import { isUuid } from "@/lib/ids";
import { canDeleteProjects } from "@/lib/project-deletion";
import { projectStatusLabel } from "@/lib/project-home";
import { projectGroupsFor } from "@/lib/project-sections";
import { loadProjectDetail } from "@/lib/projects";
import { canOpenProjects } from "@/lib/roles";

// Every page of one project (the project page, its logbooks, schedule, SWA and reports) has the
// project sidebar on the left, in place of the shared sidebar (hidden by src/styles/header.css
// while .project-frame is on the page). The items follow the same role rules as the pages; the
// backend checks again. When the project cannot be shown here (not signed in, no access, not
// found, a failure), the page is rendered as before and handles it (redirect, 404, error page).
export default async function ProjectLayout({ children, params }: { children: ReactNode; params: Promise<{ projectId: string }> }) {
  const user = await getSignedInUser();
  const { projectId } = await params;
  if (!user || !canOpenProjects(user.role) || !isUuid(projectId)) return children;
  const project = await loadProjectDetail(projectId);
  if (project === "not-found" || "error" in project) return children;

  const groups = projectGroupsFor(user.role); // the same rules as the page

  return (
    <div className="project-frame">
      <ProjectSidebar
        projectId={project.id}
        projectCode={project.project_code}
        projectName={project.name}
        location={project.location}
        statusLabel={projectStatusLabel(project.status)}
        groups={groups}
        canDelete={canDeleteProjects(user.role)}
        username={user.username}
      />
      <div className="project-content">{children}</div>
    </div>
  );
}
