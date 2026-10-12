// Shapes of the backend responses used by the pages.

export type DocumentSummary = {
  file_id: string;
  filename: string;
  upload_date: string;
};

export type AdminOverview = {
  users_total: number;
  users_by_role: Record<string, number>;
  pending_users: number;
  inactive_users: number;
  documents_total: number;
  vector_store: "ok" | "unavailable";
};

export type DashboardData = {
  dashboard: string;
  username: string;
  role: string;
  name: string | null;
  documents: DocumentSummary[] | null;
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

export type InsightGroup = {
  title: string;
  description: string;
  questions: string[];
};
