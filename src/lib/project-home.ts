// Display helpers for the project homepage (no framework imports, so they are unit-tested).
import type { ProjectSummary } from "./types";

const STATUS_LABELS: Record<ProjectSummary["status"], string> = {
  planning: "Planning",
  ongoing: "Ongoing",
  on_hold: "On hold",
  completed: "Completed",
  cancelled: "Cancelled",
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Projects whose name contains the search text (case-insensitive). Empty search = all. */
export function filterProjects(projects: ProjectSummary[], query: string): ProjectSummary[] {
  const text = query.trim().toLowerCase();
  if (!text) return projects;
  return projects.filter((project) => project.name.toLowerCase().includes(text));
}

export function projectStatusLabel(status: string): string {
  return STATUS_LABELS[status as ProjectSummary["status"]] ?? status;
}

/** "2026-01-26" -> "Jan 26, 2026". Read as a calendar date, so the time zone never shifts it. */
export function formatProjectDate(value: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return value;
  const [, year, month, day] = match;
  const name = MONTHS[Number(month) - 1];
  return name ? `${name} ${Number(day)}, ${year}` : value;
}
