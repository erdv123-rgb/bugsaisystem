import type { Metadata } from "next";
import { redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import ProfileView from "@/components/ProfileView";
import { getSignedInUser, loadProfile } from "@/lib/dashboard";
import { loadMyProjects } from "@/lib/projects";
import { canOpenProjects } from "@/lib/roles";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Profile" };

// The signed-in user's own profile, for every role (also pending users): account details,
// projects, the display name, the password and Logout. The backend decides what can change.
export default async function ProfilePage() {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  const [profile, projects] = await Promise.all([
    loadProfile(),
    // Only roles with project pages are members of projects (the backend refuses the others).
    canOpenProjects(user.role) ? loadMyProjects() : null,
  ]);
  if ("error" in profile) throw new Error(profile.error);

  return (
    <DashboardShell className="dash-profile" kicker="Account" title="Profile" intro="Your account details, projects and password." username={user.username} role={user.role}>
      <ProfileView
        initial={profile}
        projects={projects?.ok ? projects.projects.map(({ id, project_code, name, location }) => ({ id, project_code, name, location })) : []}
        projectsError={projects && !projects.ok ? projects.message : undefined}
      />
    </DashboardShell>
  );
}
