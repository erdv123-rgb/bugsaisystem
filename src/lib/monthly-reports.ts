// Monthly Progress Reports (Stage 6; /api/v1/projects/{id}/monthly-reports) and the contract
// values the manager enters on a report's statement (PUT .../monthly-reports/{reportId}/contract).
// The backend computes every value by code (no AI) and saves every generation and every contract
// change; this file only reads and formats them. Only the manager generates and enters the
// contract values; the manager and the project's site engineer and contractor members view and
// print the reports. No framework imports, so these helpers are unit-tested.

import type { FormProject } from "./forms/form-data";
import type { SwaItemResult, SwaRow, SwaTotals } from "./forms/swa";

export type MonthlyReportMonth = { month_start: string; as_of: string; mpr_no: number; logbook_days: number };

export type MonthlyReportSummary = {
  id: string;
  month_start: string;
  as_of: string;
  mpr_no: number;
  created_by: string;
  created_at: string;
};

type Columns = { previous: number; this_period: number; to_date: number };
type SwaContentRow =
  | { kind: "group"; label: string }
  | {
      kind: "item"; item_no: string; description: string; unit: string; quantity: number; unit_cost: number; amount: number; weight: number;
      qty: Columns; percent: Columns & { balance: number }; cost: Columns & { balance: number };
    };

export type MonthlyStatement = {
  original_contract_amount: number;
  revised_contract_amount: number;
  change_order: boolean;
  effectivity_date: string;
  suspension_days: number;
  extension_days: number;
  original_contract_days: number;
  revised_contract_days: number;
  original_expiry_date: string;
  revised_expiry_date: string;
  contract_time_elapsed: number;
  calendar_days_elapsed: number;
  percent_time_elapsed: number;
  /** From the PERT-CPM: the "Planning Accomplishment" row. */
  planned_percent: number;
  /** The SWA's total "% To Date" (null before any work is recorded); the slippage is actual - planned. */
  actual_percent: number | null;
  slippage: number | null;
  status: string | null;
  remarks: string;
};

export type MonthlyReportContent = {
  mpr_no: number;
  month: string;
  period_start: string;
  as_of: string;
  project: {
    project_id: string; title: string; location: string; project_cost: number; contractor: string; contract_id: string;
    start_date: string; completion_date: string; status: string;
  };
  statement: MonthlyStatement;
  logbook_days: number;
  concerns: Record<string, { text: string }[]>;
  swa: {
    rows: SwaContentRow[]; totals: { total_contract_cost: number; weight: number; percent: Columns & { balance: number }; cost: Columns & { balance: number } };
    /** How many items' progress is measured (quantities entered on the site logs), estimated or mixed (reports generated before: absent). */
    basis?: SwaBasis;
  };
};

export type MonthlyReport = MonthlyReportSummary & { content: MonthlyReportContent };

export type SwaBasis = { measured: number; estimated: number; mixed: number };

/** "Actual from measured quantities on 12 items, estimated from work days on 3." (null: nothing recorded yet). */
export function basisText(basis: SwaBasis | undefined): string | null {
  if (!basis) return null;
  const { measured, estimated, mixed } = basis;
  if (measured + estimated + mixed === 0) return null;
  const part = (count: number, text: string) => (count ? `${count} ${count === 1 ? "item" : "items"} ${text}` : "");
  const parts = [part(measured, "from quantities measured on the site logs"), part(mixed, "partly measured"), part(estimated, "estimated from work days (no quantity entered)")].filter(Boolean);
  return `SWA accomplishment: ${parts.join("; ")}.`;
}

/** Only the manager generates reports and enters contract changes (the backend checks again). */
export function canGenerateMonthlyReports(role: string): boolean {
  return role === "manager";
}

export function canEditContractChanges(role: string): boolean {
  return role === "manager";
}

/** The manager and the project's site engineer and contractor members (the backend checks membership). */
export function canViewMonthlyReports(role: string): boolean {
  return role === "manager" || role === "site_engineer" || role === "contractor";
}

export function monthlyReportsUrl(projectId: string, part?: "months" | string): string {
  const base = `/api/projects/${encodeURIComponent(projectId)}/monthly-reports`;
  return part ? `${base}/${encodeURIComponent(part)}` : base;
}

export function monthlyReportPagePath(projectId: string, reportId: string): string {
  return `/dashboard/projects/${encodeURIComponent(projectId)}/monthly-reports/${encodeURIComponent(reportId)}`;
}

/** Where the contract values entered on a saved report's statement are saved. */
export function monthlyContractUrl(projectId: string, reportId: string): string {
  return `${monthlyReportsUrl(projectId, reportId)}/contract`;
}

const text = (value: unknown): string | null => (typeof value === "string" ? value : null);
const integer = (value: unknown): number | null => (typeof value === "number" && Number.isInteger(value) ? value : null);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** "2026-03-01" -> "March 2026". */
export function monthLabel(monthStart: string): string {
  const [year, month] = monthStart.split("-").map(Number);
  return MONTHS[month - 1] ? `${MONTHS[month - 1]} ${year}` : monthStart;
}

export function parseMonths(raw: unknown): MonthlyReportMonth[] | null {
  if (!Array.isArray(raw)) return null;
  return raw.flatMap((item) => {
    const body = item as Record<string, unknown> | null;
    const start = text(body?.month_start), asOf = text(body?.as_of), mprNo = integer(body?.mpr_no), days = integer(body?.logbook_days);
    return start && asOf && mprNo !== null && days !== null ? [{ month_start: start, as_of: asOf, mpr_no: mprNo, logbook_days: days }] : [];
  });
}

function parseSummary(raw: unknown): MonthlyReportSummary | null {
  const body = raw as Record<string, unknown> | null;
  const id = text(body?.id), start = text(body?.month_start), asOf = text(body?.as_of), mprNo = integer(body?.mpr_no);
  if (!id || !start || !asOf || mprNo === null) return null;
  return { id, month_start: start, as_of: asOf, mpr_no: mprNo, created_by: text(body?.created_by) ?? "", created_at: text(body?.created_at) ?? "" };
}

export function parseMonthlySummaries(raw: unknown): MonthlyReportSummary[] | null {
  if (!Array.isArray(raw)) return null;
  return raw.map(parseSummary).filter((item): item is MonthlyReportSummary => item !== null);
}

/** A saved report with its content, or null when it is not what was expected. */
export function parseMonthlyReport(raw: unknown): MonthlyReport | null {
  const summary = parseSummary(raw);
  const content = (raw as Record<string, unknown> | null)?.content as MonthlyReportContent | undefined;
  if (!summary || !content || typeof content !== "object" || !content.project || !content.statement || !Array.isArray(content.swa?.rows)) return null;
  return { ...summary, content };
}

/** The reports grouped by month (latest month first; within a month, the latest generation first). */
export function groupByMonth(reports: MonthlyReportSummary[]): { month_start: string; mpr_no: number; reports: MonthlyReportSummary[] }[] {
  const months = new Map<string, MonthlyReportSummary[]>();
  for (const report of [...reports].sort((a, b) => b.month_start.localeCompare(a.month_start) || b.created_at.localeCompare(a.created_at))) {
    months.set(report.month_start, [...(months.get(report.month_start) ?? []), report]);
  }
  return [...months.values()].map((items) => ({ month_start: items[0].month_start, mpr_no: items[0].mpr_no, reports: items }));
}

export type ContractInputs = { amount: string; suspension: string; extension: string };

/** The editable statement cells as saved on the report (blank amount = no change order). */
export function contractInputs(statement: MonthlyStatement): ContractInputs {
  return {
    amount: statement.change_order ? String(statement.revised_contract_amount) : "",
    suspension: String(statement.suspension_days),
    extension: String(statement.extension_days),
  };
}

/** What Save sends, or the problem with the typed values (the backend checks again). */
export function contractChangePayload(amount: string, suspension: string, extension: string):
  { ok: true; payload: { revised_contract_amount: number | null; suspension_days: number; extension_days: number } } | { ok: false; message: string } {
  const cleaned = amount.replace(/,/g, "").trim();
  const revised = cleaned === "" ? null : Number(cleaned);
  if (revised !== null && (!Number.isFinite(revised) || revised < 0)) return { ok: false, message: "Enter the revised contract amount as a number, or leave it blank." };
  const days = (value: string) => (value.trim() === "" ? 0 : Number(value));
  const suspensionDays = days(suspension), extensionDays = days(extension);
  if (![suspensionDays, extensionDays].every((value) => Number.isInteger(value) && value >= 0)) {
    return { ok: false, message: "Enter the suspension and extension as whole days (0 for none)." };
  }
  return { ok: true, payload: { revised_contract_amount: revised, suspension_days: suspensionDays, extension_days: extensionDays } };
}

// --- The values on the form ---------------------------------------------------------------------

const STATUSES = new Set<string>(["planning", "ongoing", "on_hold", "completed", "cancelled"]);
const money = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const percent = (value: number) => `${value.toFixed(2)}%`;
const days = (value: number) => (value === 0 ? "None" : `${value} C.D.`);

export function monthlyProject(content: MonthlyReportContent): FormProject {
  const project = content.project;
  return {
    projectId: project.project_id, title: project.title, location: project.location, projectCost: project.project_cost,
    contractor: project.contractor, contractId: project.contract_id, startDate: project.start_date, completionDate: project.completion_date,
    status: (STATUSES.has(project.status) ? project.status : "ongoing") as FormProject["status"],
  };
}

/** The Statement of Time Elapsed and Work Accomplished in the printed order (13 rows), then the Remarks. */
export function statementTexts(statement: MonthlyStatement, formatDate: (isoDate: string) => string): { rows: string[]; remarks: string } {
  return {
    rows: [
      money.format(statement.original_contract_amount),
      money.format(statement.revised_contract_amount),
      formatDate(statement.effectivity_date),
      days(statement.suspension_days),
      days(statement.extension_days),
      `${statement.revised_contract_days} C.D.`,
      formatDate(statement.original_expiry_date),
      formatDate(statement.revised_expiry_date),
      `${statement.contract_time_elapsed} C.D.`,
      `${statement.calendar_days_elapsed} C.D.`,
      percent(statement.percent_time_elapsed),
      percent(statement.planned_percent),
      statement.slippage === null ? "—" : `${statement.slippage > 0 ? "+" : ""}${percent(statement.slippage)}`,
    ],
    remarks: statement.remarks,
  };
}

const columns = (value: Columns) => ({ previous: value.previous, thisPeriod: value.this_period, toDate: value.to_date });

/** The saved SWA as the official SWA pages draw it (rows, each item's computed columns, the totals). */
export function swaFromContent(content: MonthlyReportContent): { rows: SwaRow[]; items: (SwaItemResult | null)[]; totals: SwaTotals } {
  const rows: SwaRow[] = [];
  const items: (SwaItemResult | null)[] = [];
  for (const row of content.swa.rows) {
    if (row.kind === "group") {
      rows.push({ kind: "group", label: row.label });
      items.push(null);
      continue;
    }
    rows.push({
      kind: "item", itemNo: row.item_no, description: row.description, unit: row.unit, quantity: row.quantity, unitCost: row.unit_cost,
      totalContractCost: row.amount, previousQty: row.qty.previous, thisPeriodQty: row.qty.this_period,
    });
    items.push({
      unitCost: row.unit_cost, weight: row.weight, qty: columns(row.qty),
      percent: { ...columns(row.percent), balance: row.percent.balance }, cost: { ...columns(row.cost), balance: row.cost.balance },
    });
  }
  const totals = content.swa.totals;
  return {
    rows,
    items,
    totals: {
      totalContractCost: totals.total_contract_cost, weight: totals.weight,
      percent: { ...columns(totals.percent), balance: totals.percent.balance }, cost: { ...columns(totals.cost), balance: totals.cost.balance },
    },
  };
}
