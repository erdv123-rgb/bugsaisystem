// Rules of the project assignment page (no framework imports, so they are unit-tested).
// They only decide what the page offers; the backend enforces every permission itself.
import type { ProjectSummary } from "./types";

export type ProjectMember = { user_id: string; username: string; name: string | null; email: string | null; role: string; assigned_at: string };
export type AssignableUser = { user_id: string; username: string; name: string | null; email: string | null; role: string };

/** "all": manager (every project, creates projects, manages members). "view": site engineer
 *  (own projects, sees the members, never changes them). "none": admin (accounts only),
 *  contractor and pending. */
export type AssignmentAccess = "all" | "view" | "none";

export function assignmentAccess(role: string): AssignmentAccess {
  if (role === "manager") return "all";
  if (role === "site_engineer") return "view";
  return "none";
}

/** "Juan Dela Cruz (juan)", or the username when no name is recorded. */
export function userLabel(user: { username: string; name: string | null }): string {
  const name = user.name?.trim();
  return name && name !== user.username ? `${name} (${user.username})` : user.username;
}

export const PROJECT_STATUSES: ProjectSummary["status"][] = ["planning", "ongoing", "on_hold", "completed", "cancelled"];

export type NewProjectForm = {
  project_code: string;
  name: string;
  location: string;
  latitude: string;
  longitude: string;
  start_date: string;
  end_date: string;
  status: string;
};

export const EMPTY_PROJECT_FORM: NewProjectForm = {
  project_code: "", name: "", location: "", latitude: "", longitude: "", start_date: "", end_date: "", status: "planning",
};

export type NewProjectPayload = {
  project_code: string;
  name: string;
  location: string;
  latitude: number | null;
  longitude: number | null;
  start_date: string;
  end_date: string;
  status: ProjectSummary["status"];
};

function coordinate(value: string, limit: number, label: string): number | null | string {
  if (!value.trim()) return null;
  const number = Number(value);
  if (!Number.isFinite(number) || Math.abs(number) > limit) return `${label} must be a number between -${limit} and ${limit}.`;
  return number;
}

/**
 * The POST /projects body, or the first problem to fix. Project code and name are the
 * project's identity; location and the start and end dates are also required, because
 * the existing project record requires them.
 */
export function validateNewProject(form: NewProjectForm): { ok: true; payload: NewProjectPayload } | { ok: false; message: string } {
  const code = form.project_code.trim();
  const name = form.name.trim();
  const location = form.location.trim();
  if (!code) return { ok: false, message: "Enter the project code." };
  if (!name) return { ok: false, message: "Enter the project name." };
  if (!location) return { ok: false, message: "Enter the project location." };
  if (!form.start_date) return { ok: false, message: "Choose the start date." };
  if (!form.end_date) return { ok: false, message: "Choose the end date." };
  if (form.end_date < form.start_date) return { ok: false, message: "The end date cannot be before the start date." };
  const latitude = coordinate(form.latitude, 90, "Latitude");
  if (typeof latitude === "string") return { ok: false, message: latitude };
  const longitude = coordinate(form.longitude, 180, "Longitude");
  if (typeof longitude === "string") return { ok: false, message: longitude };
  if (!PROJECT_STATUSES.includes(form.status as ProjectSummary["status"])) return { ok: false, message: "Choose a project status." };
  return {
    ok: true,
    payload: { project_code: code, name, location, latitude, longitude, start_date: form.start_date, end_date: form.end_date, status: form.status as ProjectSummary["status"] },
  };
}
