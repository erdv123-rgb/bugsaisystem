// Shapes of the backend responses used by the pages.

export type AdminOverview = {
  users_total: number;
  users_by_role: Record<string, number>;
  pending_users: number;
  inactive_users: number;
  vector_store: "ok" | "unavailable";
};

export type DashboardData = {
  dashboard: string;
  username: string;
  role: string;
  name: string | null;
  admin: AdminOverview | null;
};

/** A project from GET /api/v1/projects/me (dates are YYYY-MM-DD). */
export type ProjectSummary = {
  id: string;
  project_code: string;
  name: string;
  location: string;
  latitude: number | null;
  longitude: number | null;
  start_date: string;
  end_date: string;
  status: "planning" | "ongoing" | "on_hold" | "completed" | "cancelled";
  created_at: string;
  updated_at: string;
};
