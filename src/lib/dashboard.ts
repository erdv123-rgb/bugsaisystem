// Server-side only: loads dashboard data for server components and enforces the role.
// The backend allows each /api/v1/dashboards/<slug> endpoint only for its own role, so
// a user who types another role's dashboard URL is sent to their own dashboard instead.
import { cache } from "react";
import { redirect } from "next/navigation";
import { getSessionToken, proxyToBackend } from "./backend";
import { parseProfile } from "./profile";
import type { Profile } from "./profile";
import { dashboardPathFor } from "./roles";
import type { DashboardSlug } from "./roles";
import type { DashboardData } from "./types";

/** The signed-in user's username and role from the backend, or null when not signed in. Asked
 *  once per request: the layout (navigation) and the page share the answer. */
export const getSignedInUser = cache(async (): Promise<{ username: string; role: string } | null> => {
  if (!(await getSessionToken())) return null;
  const response = await proxyToBackend("/api/v1/auth/me");
  if (!response.ok) return null;
  try {
    const data = (await response.json()) as { username?: unknown; role?: unknown };
    return typeof data.username === "string" && typeof data.role === "string" ? { username: data.username, role: data.role } : null;
  } catch {
    return null;
  }
});

/** The signed-in user's own profile (GET /api/v1/auth/profile); signed out: to the sign-in page. */
export async function loadProfile(): Promise<Profile | { error: string }> {
  if (!(await getSessionToken())) redirect("/");
  const response = await proxyToBackend("/api/v1/auth/profile");
  if (response.status === 401) redirect("/");
  const failed = { error: "Your profile could not be loaded. Please try again." };
  if (!response.ok) return failed;
  try {
    return parseProfile(await response.json()) ?? failed;
  } catch {
    return failed;
  }
}

/** The signed-in user's role from the backend, or null when not signed in. */
export async function getSignedInRole(): Promise<string | null> {
  return (await getSignedInUser())?.role ?? null;
}

export async function loadDashboard(slug: DashboardSlug): Promise<DashboardData> {
  if (!(await getSessionToken())) redirect("/");

  const response = await proxyToBackend(`/api/v1/dashboards/${slug}`);
  if (response.status === 401) redirect("/");
  if (response.status === 403) {
    // Not this user's dashboard: go to the one that matches their database role.
    const role = await getSignedInRole();
    redirect(role ? dashboardPathFor(role) : "/");
  }
  if (!response.ok) throw new Error("The dashboard could not be loaded.");
  return (await response.json()) as DashboardData;
}
