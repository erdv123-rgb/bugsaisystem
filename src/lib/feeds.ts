// Server-side only: loads the main dashboard feeds and the project page's revisions, members,
// memoranda and weekly reports. Import this only from server components. The backend enforces every rule.
import { redirect } from "next/navigation";
import { proxyToBackend } from "./backend";
import { parseAlerts, parseNotifications } from "./dashboard-feeds";
import type { ContractorNotifications, DashboardAlerts, PertCpmRevision } from "./dashboard-feeds";
import { parseMemoranda } from "./memoranda";
import type { Memorandum } from "./memoranda";
import type { ProjectMember } from "./project-assignment";
import { parseMonthlyReport, parseMonthlySummaries, parseMonths } from "./monthly-reports";
import type { MonthlyReport, MonthlyReportMonth, MonthlyReportSummary } from "./monthly-reports";
import { parseReport, parseSummaries, parseWeeks } from "./weekly-reports";
import type { WeeklyReport, WeeklyReportSummary, WeeklyReportWeek } from "./weekly-reports";

type Loaded<T> = { ok: true; data: T } | { ok: false; message: string };

async function load<T>(path: string, parse: (data: unknown) => T | null, failure: string): Promise<Loaded<T>> {
  const response = await proxyToBackend(path);
  if (response.status === 401) redirect("/");
  if (!response.ok) return { ok: false, message: failure };
  try {
    const data = parse(await response.json());
    return data === null ? { ok: false, message: failure } : { ok: true, data };
  } catch {
    return { ok: false, message: failure };
  }
}

const list = <T>(data: unknown): T[] | null => (Array.isArray(data) ? (data as T[]) : null);

/** Managers (every project), site engineers and contractors (their projects): GET /api/v1/alerts. */
export function loadAlerts(): Promise<Loaded<DashboardAlerts>> {
  return load("/api/v1/alerts", parseAlerts, "Alerts could not be loaded. Please try again.");
}

/** Contractors only (GET /api/v1/notifications). */
export function loadContractorNotifications(): Promise<Loaded<ContractorNotifications>> {
  return load("/api/v1/notifications", parseNotifications, "Notifications could not be loaded. Please try again.");
}

export function loadProjectRevisions(projectId: string): Promise<Loaded<PertCpmRevision[]>> {
  return load(`/api/v1/projects/${projectId}/pert-cpm/revisions`, list<PertCpmRevision>, "PERT-CPM revisions could not be loaded.");
}

export function loadProjectMembers(projectId: string): Promise<Loaded<ProjectMember[]>> {
  return load(`/api/v1/projects/${projectId}/members`, list<ProjectMember>, "Project members could not be loaded.");
}

/** Managers and member site engineers (GET /api/v1/projects/{id}/memoranda). */
export function loadProjectMemoranda(projectId: string): Promise<Loaded<Memorandum[]>> {
  return load(`/api/v1/projects/${projectId}/memoranda`, parseMemoranda, "The memoranda could not be loaded.");
}

/** The manager and member site engineers and contractors (GET /api/v1/projects/{id}/weekly-reports). */
export function loadWeeklyReports(projectId: string): Promise<Loaded<WeeklyReportSummary[]>> {
  return load(`/api/v1/projects/${projectId}/weekly-reports`, parseSummaries, "The weekly reports could not be loaded.");
}

/** Managers only: the weeks with verified logbooks. */
export function loadWeeklyReportWeeks(projectId: string): Promise<Loaded<WeeklyReportWeek[]>> {
  return load(`/api/v1/projects/${projectId}/weekly-reports/weeks`, parseWeeks, "The weeks could not be loaded.");
}

/** The manager and member site engineers and contractors (GET /api/v1/projects/{id}/monthly-reports). */
export function loadMonthlyReports(projectId: string): Promise<Loaded<MonthlyReportSummary[]>> {
  return load(`/api/v1/projects/${projectId}/monthly-reports`, parseMonthlySummaries, "The monthly reports could not be loaded.");
}

/** Managers only: the months with verified logbooks. */
export function loadMonthlyReportMonths(projectId: string): Promise<Loaded<MonthlyReportMonth[]>> {
  return load(`/api/v1/projects/${projectId}/monthly-reports/months`, parseMonths, "The months could not be loaded.");
}

/** One saved monthly report, or "not-found" (also for a project the user may not open). */
export async function loadMonthlyReport(projectId: string, reportId: string): Promise<Loaded<MonthlyReport> | "not-found"> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/monthly-reports/${reportId}`);
  if (response.status === 401) redirect("/");
  if (response.status === 404 || response.status === 403) return "not-found";
  if (!response.ok) return { ok: false, message: "The report could not be loaded." };
  const report = parseMonthlyReport(await response.json().catch(() => null));
  return report ? { ok: true, data: report } : { ok: false, message: "The report could not be loaded." };
}

/** One saved report, or "not-found" (also for a project the user may not open). */
export async function loadWeeklyReport(projectId: string, reportId: string): Promise<Loaded<WeeklyReport> | "not-found"> {
  const response = await proxyToBackend(`/api/v1/projects/${projectId}/weekly-reports/${reportId}`);
  if (response.status === 401) redirect("/");
  if (response.status === 404 || response.status === 403) return "not-found";
  if (!response.ok) return { ok: false, message: "The report could not be loaded." };
  const report = parseReport(await response.json().catch(() => null));
  return report ? { ok: true, data: report } : { ok: false, message: "The report could not be loaded." };
}
