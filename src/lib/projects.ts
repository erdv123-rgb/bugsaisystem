// Server-side only: loads projects for the project homepage and the project assignment page.
// Import this only from server components.
import { redirect } from "next/navigation";
import { cache } from "react";
import { proxyToBackend } from "./backend";
import { parseLogbookDetail, parseLogbookList } from "./daily-logbooks";
import type { LogbookDetail, LogbookSummary } from "./daily-logbooks";
import { parseProjectActivities } from "./project-activities";
import type { ProjectActivities } from "./project-activities";
import type { ProjectDetail } from "./project-detail";
import { parseLogbookLinks, parseProjectProgress } from "./progress";
import { parseProgressSheet } from "./progress-sheet";
import type { ProgressSheet } from "./progress-sheet";
import type { LogbookLinks, ProjectProgress } from "./progress";
import type { ProjectSummary } from "./types";
import { parseSwaDetail } from "./swa-uploads";
import type { SwaDetail } from "./swa-uploads";
import { parseProjectWeather, WEATHER_UNAVAILABLE } from "./weather";
import type { ProjectWeather } from "./weather";

export type MyProjects = { ok: true; projects: ProjectSummary[] } | { ok: false; message: string };

async function result(response: Response): Promise<MyProjects> {
  if (response.status === 401) redirect("/");
  if (!response.ok) {
    let detail: unknown;
    try {
      detail = ((await response.json()) as { detail?: unknown }).detail;
    } catch {
      // handled below
    }
    return { ok: false, message: typeof detail === "string" ? detail : "Your projects could not be loaded. Please try again." };
  }
  return { ok: true, projects: (await response.json()) as ProjectSummary[] };
}

/**
 * The projects the signed-in user is a member of (existing GET /api/v1/projects/me).
 * The backend decides access from the database role and project membership. Pending users
 * are refused there (403), so the pending page never calls this.
 */
export async function loadMyProjects(): Promise<MyProjects> {
  return result(await proxyToBackend("/api/v1/projects/me"));
}

/** Every project (GET /api/v1/projects); the backend allows only admins and managers. */
export async function loadAllProjects(): Promise<MyProjects> {
  return result(await proxyToBackend("/api/v1/projects"));
}

/**
 * One project and its PERT-CPM baseline (GET /api/v1/projects/{id}). The backend allows
 * admins and managers on every project and other users on their own projects; everything
 * else is "not found", so the page cannot be used to probe project IDs.
 */
// cache(): the project layout (sidebar) and the page ask for the same project in one request.
export const loadProjectDetail = cache(async (projectId: string): Promise<ProjectDetail | "not-found" | { error: string }> => {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}`);
  if (response.status === 401) redirect("/");
  if (response.status === 404 || response.status === 403 || response.status === 422) return "not-found";
  if (!response.ok) return { error: "The project could not be loaded. Please try again." };
  return (await response.json()) as ProjectDetail;
});

/** The progress in the official PERT-CPM layout (GET /api/v1/projects/{id}/progress/sheet). */
export async function loadProgressSheet(projectId: string): Promise<ProgressSheet | { error: string }> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/progress/sheet`);
  if (response.status === 401) redirect("/");
  const failed = { error: "The PERT-CPM progress could not be loaded. Please try again." };
  if (!response.ok) return failed;
  try {
    return parseProgressSheet(await response.json()) ?? failed;
  } catch {
    return failed;
  }
}

/** The project's PERT-CPM activities, imported by a manager (GET /api/v1/projects/{id}/activities). */
export async function loadProjectActivities(projectId: string): Promise<ProjectActivities | { error: string }> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/activities`);
  if (response.status === 401) redirect("/");
  const failed = { error: "The PERT-CPM activities could not be loaded. Please try again." };
  if (!response.ok) return failed;
  try {
    return parseProjectActivities(await response.json()) ?? failed;
  } catch {
    return failed;
  }
}

/** The project's Daily Logbooks, newest date first (GET /api/v1/projects/{id}/logbooks). */
export async function loadProjectLogbooks(projectId: string): Promise<{ ok: true; logbooks: LogbookSummary[] } | { ok: false; message: string }> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/logbooks`);
  if (response.status === 401) redirect("/");
  const failed = { ok: false as const, message: "The daily logbooks could not be loaded. Please try again." };
  if (!response.ok) return failed;
  try {
    const logbooks = parseLogbookList(await response.json());
    return logbooks ? { ok: true, logbooks } : failed;
  } catch {
    return failed;
  }
}

/** One Daily Logbook with its values (GET /api/v1/projects/{id}/logbooks/{logbookId}). */
export async function loadLogbook(projectId: string, logbookId: string): Promise<LogbookDetail | "not-found" | { error: string }> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}`);
  if (response.status === 401) redirect("/");
  if (response.status === 404 || response.status === 403 || response.status === 422) return "not-found";
  const failed = { error: "The logbook could not be loaded. Please try again." };
  if (!response.ok) return failed;
  try {
    return parseLogbookDetail(await response.json()) ?? failed;
  } catch {
    return failed;
  }
}

/** A saved SWA (GET .../swa/{id}): its figures, checks, items and whether its Excel is kept. */
export async function loadSwaUpload(projectId: string, uploadId: string): Promise<SwaDetail | "not-found" | { error: string }> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/swa/${uploadId}`);
  if (response.status === 401) redirect("/");
  if (response.status === 404 || response.status === 403 || response.status === 422) return "not-found";
  const failed = { error: "The SWA could not be loaded. Please try again." };
  if (!response.ok) return failed;
  try {
    return parseSwaDetail(await response.json()) ?? failed;
  } catch {
    return failed;
  }
}

/** A verified logbook's activity lines and their PERT-CPM links (GET .../logbooks/{id}/links). */
export async function loadLogbookLinks(projectId: string, logbookId: string): Promise<LogbookLinks | { error: string }> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/logbooks/${logbookId}/links`);
  if (response.status === 401) redirect("/");
  const failed = { error: "The links to the PERT-CPM could not be loaded. Please try again." };
  if (!response.ok) return failed;
  try {
    return parseLogbookLinks(await response.json()) ?? failed;
  } catch {
    return failed;
  }
}

/** Planned vs. actual progress as of a date (GET /api/v1/projects/{id}/progress?as_of=...). */
export async function loadProjectProgress(projectId: string, asOf: string): Promise<ProjectProgress | { error: string }> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/progress?as_of=${encodeURIComponent(asOf)}`);
  if (response.status === 401) redirect("/");
  const failed = { error: "The progress could not be loaded. Please try again." };
  if (!response.ok) return failed;
  try {
    return parseProjectProgress(await response.json()) ?? failed;
  } catch {
    return failed;
  }
}

/** Each project's progress as of a date, keyed by project id (the homepage project cards). */
export async function loadProgressByProject(projects: { id: string }[], asOf: string): Promise<Record<string, ProjectProgress | { error: string }>> {
  return Object.fromEntries(await Promise.all(projects.map(async (project) => [project.id, await loadProjectProgress(project.id, asOf)] as const)));
}

/**
 * The project's 7-day forecast (GET /api/v1/projects/{id}/weather). The backend calls
 * Open-Meteo at the project's stored coordinates and caches the result; without coordinates
 * this function does not call the backend at all. Failures are shown, never filled in.
 */
export async function loadProjectWeather(projectId: string, hasCoordinates: boolean): Promise<ProjectWeather> {
  if (!hasCoordinates) return { status: "no-coordinates" };
  // proxyToBackend turns network errors and timeouts into error responses (it never throws).
  // 30 s stays above the backend's worst case: two 8 s Open-Meteo requests, a 1 s pause and one 8 s MET Norway request.
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/weather`, {}, { timeoutMs: 30_000 });
  if (response.status === 401) redirect("/");
  if (!response.ok) return { status: "unavailable", message: WEATHER_UNAVAILABLE };
  try {
    return parseProjectWeather(await response.json());
  } catch {
    return { status: "unavailable", message: WEATHER_UNAVAILABLE };
  }
}
