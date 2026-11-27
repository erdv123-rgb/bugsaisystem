// Weekly Accomplishment Reports of a project (SD-ECO-ECO-009, Stage 6;
// /api/v1/projects/{id}/weekly-reports). The backend builds them by code from the verified data
// of a Monday-Sunday week (no AI) and saves every generation. Only the manager generates; the
// manager and the project's site engineer and contractor members view and print them. No
// framework imports, so these helpers are unit-tested.

import type { Extracted } from "./forms/extracted";
import type { FormProject, WeeklyData } from "./forms/form-data";

export type WeeklyReportWeek = { week_start: string; week_end: string; war_no: number; logbook_days: number };

export type WeeklyReportSummary = {
  id: string;
  week_start: string;
  week_end: string;
  war_no: number;
  created_by: string;
  created_at: string;
};

type Item = { text: string };
export type WeeklyReportContent = {
  war_no: number;
  period_from: string;
  period_to: string;
  project: {
    project_id: string;
    title: string;
    location: string;
    project_cost: number;
    contractor: string;
    contract_id: string;
    start_date: string;
    completion_date: string;
    status: string;
  };
  logbook_days: number;
  accomplishments: Item[];
  concerns: Record<string, Item[]>;
  look_ahead: Item[];
};

export type WeeklyReport = WeeklyReportSummary & { content: WeeklyReportContent };

/** Only the manager generates (the backend checks again). */
export function canGenerateWeeklyReports(role: string): boolean {
  return role === "manager";
}

/** The manager and the project's site engineer and contractor members (the backend checks membership). */
export function canViewWeeklyReports(role: string): boolean {
  return role === "manager" || role === "site_engineer" || role === "contractor";
}

export function weeklyReportsUrl(projectId: string, part?: "weeks" | string): string {
  const base = `/api/projects/${encodeURIComponent(projectId)}/weekly-reports`;
  return part ? `${base}/${encodeURIComponent(part)}` : base;
}

export function weeklyReportPagePath(projectId: string, reportId: string): string {
  return `/dashboard/projects/${encodeURIComponent(projectId)}/weekly-reports/${encodeURIComponent(reportId)}`;
}

const text = (value: unknown): string | null => (typeof value === "string" ? value : null);
const integer = (value: unknown): number | null => (typeof value === "number" && Number.isInteger(value) ? value : null);

export function parseWeeks(raw: unknown): WeeklyReportWeek[] | null {
  if (!Array.isArray(raw)) return null;
  return raw.flatMap((item) => {
    const body = item as Record<string, unknown> | null;
    const start = text(body?.week_start), end = text(body?.week_end), warNo = integer(body?.war_no), days = integer(body?.logbook_days);
    return start && end && warNo !== null && days !== null ? [{ week_start: start, week_end: end, war_no: warNo, logbook_days: days }] : [];
  });
}

function parseSummary(raw: unknown): WeeklyReportSummary | null {
  const body = raw as Record<string, unknown> | null;
  const id = text(body?.id), start = text(body?.week_start), end = text(body?.week_end), warNo = integer(body?.war_no);
  if (!id || !start || !end || warNo === null) return null;
  return { id, week_start: start, week_end: end, war_no: warNo, created_by: text(body?.created_by) ?? "", created_at: text(body?.created_at) ?? "" };
}

export function parseSummaries(raw: unknown): WeeklyReportSummary[] | null {
  if (!Array.isArray(raw)) return null;
  return raw.map(parseSummary).filter((item): item is WeeklyReportSummary => item !== null);
}

/** A saved report with its content, or null when it is not what was expected. */
export function parseReport(raw: unknown): WeeklyReport | null {
  const summary = parseSummary(raw);
  const content = (raw as Record<string, unknown> | null)?.content as WeeklyReportContent | undefined;
  if (!summary || !content || typeof content !== "object" || !content.project || !Array.isArray(content.accomplishments)) return null;
  return { ...summary, content };
}

/** The saved reports as a list: ONE row per WAR No. (1, 2, 3… in order) showing the week's newest
 *  report; a week generated more than once keeps its older versions (newest first) under it. */
export function weeklyReportRows(reports: WeeklyReportSummary[]): { report: WeeklyReportSummary; older: WeeklyReportSummary[] }[] {
  const sorted = [...reports].sort((a, b) => a.war_no - b.war_no || a.week_start.localeCompare(b.week_start) || b.created_at.localeCompare(a.created_at));
  const rows: { report: WeeklyReportSummary; older: WeeklyReportSummary[] }[] = [];
  for (const report of sorted) {
    const last = rows[rows.length - 1];
    if (last && last.report.week_start === report.week_start) last.older.push(report);
    else rows.push({ report, older: [] });
  }
  return rows;
}

const STATUSES = new Set<string>(["planning", "ongoing", "on_hold", "completed", "cancelled"]);
const exact = (value: string): Extracted => ({ value, confidence: 1 }); // generated from verified data: nothing to review

/** The saved values placed on the official form (CONCERNS.weekly rows: the three concerns and the look-ahead). */
export function weeklyFormValues(content: WeeklyReportContent, formatDate: (isoDate: string) => string): { project: FormProject; data: WeeklyData } {
  const project = content.project;
  const items = (list: Item[] | undefined) => (list ?? []).map((item) => exact(item.text));
  return {
    project: {
      projectId: project.project_id, title: project.title, location: project.location, projectCost: project.project_cost,
      contractor: project.contractor, contractId: project.contract_id, startDate: project.start_date, completionDate: project.completion_date,
      status: (STATUSES.has(project.status) ? project.status : "ongoing") as FormProject["status"],
    },
    data: {
      warNo: exact(String(content.war_no)),
      periodFrom: exact(formatDate(content.period_from)),
      periodTo: exact(formatDate(content.period_to)),
      accomplishments: items(content.accomplishments),
      concerns: {
        "Issues/ Risk:": items(content.concerns["Issues/ Risk:"]),
        "Personnel/ Equipment Constraints:": items(content.concerns["Personnel/ Equipment Constraints:"]),
        "Mitigation/ Contingency:": items(content.concerns["Mitigation/ Contingency:"]),
        "Look ahead:": items(content.look_ahead),
      },
    },
  };
}
