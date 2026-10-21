// Role names, labels and dashboard paths. Display only: the role itself always comes
// from the backend (database), and the backend decides who may open which dashboard.

export const ROLE_LABELS: Record<string, string> = {
  admin: "Admin",
  site_engineer: "Site engineer",
  manager: "Manager",
  contractor: "Contractor",
  pending: "Pending approval",
};

export const DASHBOARD_PATHS: Record<string, string> = {
  admin: "/dashboard/admin",
  site_engineer: "/dashboard/site-engineer",
  manager: "/dashboard/manager",
  contractor: "/dashboard/contractor",
  pending: "/dashboard/pending",
};

export type DashboardSlug = "admin" | "site-engineer" | "manager" | "contractor" | "pending";

/** Roles that work with projects (WORKSPACE_ROLES in the backend). The admin manages accounts
 *  and security only and never sees project data; pending users have no access. */
export function canOpenProjects(role: string): boolean {
  return role === "manager" || role === "site_engineer" || role === "contractor";
}

/** Where a signed-in user with this role belongs. Unknown roles go to the sign-in page. */
export function dashboardPathFor(role: unknown): string {
  return typeof role === "string" && Object.hasOwn(DASHBOARD_PATHS, role) ? DASHBOARD_PATHS[role] : "/";
}

export function roleLabel(role: unknown): string {
  return typeof role === "string" && Object.hasOwn(ROLE_LABELS, role) ? ROLE_LABELS[role] : "Unknown role";
}
