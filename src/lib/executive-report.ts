// The Executive Report of the Memoranda (/api/v1/projects/{id}/executive-report?as_of=): built by
// code on the backend (no AI), with the ACTUAL % taken from the Statement of Work Accomplished
// (the SWA's total "% To Date"), the planned % from the PERT-CPM and the SWA's cost columns. This
// file reads it and turns it (and any memorandum letter) into the document downloaded as DOCX or
// PDF. Only type imports, so these helpers are unit-tested.

import type { DocBlock, DocModel } from "./doc-export";

export type ExecutiveStatus = "far_ahead" | "ahead" | "on_track" | "behind" | "critical";

export type ExecutiveWorkGroup = {
  label: string; amount: number; weight: number; percent_to_date: number; cost_to_date: number; cost_balance: number; accomplished: number;
};

export type ExecutiveActivity = {
  code: string; description: string; is_critical: boolean; planned_percent: number; actual_percent: number; slippage: number;
  delay_days: number; planned_finish: string; forecast_finish: string | null;
};

export type ExecutiveReport = {
  as_of: string;
  period_start: string;
  project: { project_id: string; title: string; location: string; project_cost: number; contractor: string; start_date: string; completion_date: string; status: string };
  contract: {
    original_contract_amount: number; revised_contract_amount: number; change_order: boolean; effectivity_date: string;
    suspension_days: number; extension_days: number; original_contract_days: number; revised_contract_days: number;
    original_expiry_date: string; revised_expiry_date: string; contract_time_elapsed: number; calendar_days_elapsed: number; percent_time_elapsed: number;
  };
  progress: {
    planned_percent: number; actual_percent: number; actual_source: "swa"; slippage: number; status: ExecutiveStatus | null; remarks: string;
    this_period_percent: number; previous_percent: number;
  };
  financial: { total_contract_cost: number; cost_previous: number; cost_this_period: number; cost_to_date: number; cost_balance: number; cost_percent: number };
  work_groups: ExecutiveWorkGroup[];
  attention: ExecutiveActivity[];
  recommendations: string[];
  /** The same letter head as the memoranda (letterhead, date, addressee, subject, salutation). */
  subject: string;
  header: string | null;
  closing: string | null;
};

/** A safe file name: "Executive Report - PRJ-001 - 2026-11-24.pdf". */
export function fileName(parts: (string | null | undefined)[], extension: "docx" | "pdf"): string {
  const base = parts.filter((part): part is string => Boolean(part && part.trim())).join(" - ");
  const clean = base.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 150) || "document";
  return `${clean}.${extension}`;
}

export const EXECUTIVE_REPORT_TITLE = "Executive Report";

export const STATUS_TEXT: Record<ExecutiveStatus, string> = {
  far_ahead: "Far ahead of schedule",
  ahead: "Ahead of schedule",
  on_track: "On schedule",
  behind: "Behind schedule",
  critical: "Critically behind schedule",
};

export function executiveReportUrl(projectId: string, asOf?: string, recipientId?: string): string {
  const base = `/api/projects/${encodeURIComponent(projectId)}/executive-report`;
  const query = new URLSearchParams();
  if (asOf && /^\d{4}-\d{2}-\d{2}$/.test(asOf)) query.set("as_of", asOf);
  if (recipientId) query.set("recipient_id", recipientId);
  const text = query.toString();
  return text ? `${base}?${text}` : base;
}

const isNumber = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);

/** The report from the backend, or null when it is not what was expected. */
export function parseExecutiveReport(raw: unknown): ExecutiveReport | null {
  const body = raw as Partial<ExecutiveReport> | null;
  if (!body || typeof body.as_of !== "string" || !body.project || !body.contract || !body.progress || !body.financial) return null;
  if (!isNumber(body.progress.planned_percent) || !isNumber(body.progress.actual_percent) || !isNumber(body.financial.cost_to_date)) return null;
  return {
    ...(body as ExecutiveReport),
    work_groups: Array.isArray(body.work_groups) ? body.work_groups : [],
    attention: Array.isArray(body.attention) ? body.attention : [],
    recommendations: Array.isArray(body.recommendations) ? body.recommendations.filter((item) => typeof item === "string") : [],
    subject: typeof body.subject === "string" ? body.subject : `${EXECUTIVE_REPORT_TITLE} as of ${longDate(body.as_of)}`,
    header: typeof body.header === "string" ? body.header : null,
    closing: typeof body.closing === "string" ? body.closing : null,
  };
}

// --- Formatting --------------------------------------------------------------------------------------

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const moneyFormat = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** "2026-11-24" -> "November 24, 2026". */
export function longDate(value: string | null | undefined): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? "");
  if (!match) return value ?? "—";
  const name = MONTHS[Number(match[2]) - 1];
  return name ? `${name} ${Number(match[3])}, ${match[1]}` : (value ?? "—");
}

export const money = (value: number) => `PHP ${moneyFormat.format(value)}`;
export const pct = (value: number) => `${value.toFixed(2)}%`;
export const signedPct = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
const days = (value: number) => (value === 0 ? "None" : `${value} C.D.`);

/** "Behind schedule" etc., or the backend's remark when there is no actual progress yet. */
export function statusText(report: ExecutiveReport): string {
  return report.progress.status ? STATUS_TEXT[report.progress.status] : report.progress.remarks;
}

/** The report's opening summary (one paragraph). */
export function executiveSummary(report: ExecutiveReport): string {
  const { progress, financial, contract } = report;
  const asOf = longDate(report.as_of);
  if (!progress.status) {
    return `As of ${asOf}, no accomplishment is recorded on the Statement of Work Accomplished (SWA) yet, against a planned accomplishment of ${pct(progress.planned_percent)}. `
      + `${pct(contract.percent_time_elapsed)} of the contract time has elapsed (${contract.contract_time_elapsed} of ${contract.revised_contract_days} calendar days).`;
  }
  const direction = progress.slippage < 0 ? "a slippage of" : "a variance of";
  return `As of ${asOf}, the project's actual accomplishment per the Statement of Work Accomplished (SWA) is ${pct(progress.actual_percent)} `
    + `against a planned ${pct(progress.planned_percent)}, ${direction} ${signedPct(progress.slippage)}; the project is ${statusText(report).toLowerCase()}. `
    + `Work accomplished to date is valued at ${money(financial.cost_to_date)} (${pct(financial.cost_percent)} of ${money(financial.total_contract_cost)}), `
    + `with ${pct(contract.percent_time_elapsed)} of the contract time elapsed (${contract.contract_time_elapsed} of ${contract.revised_contract_days} calendar days).`;
}

// --- The document (DOCX / PDF) -------------------------------------------------------------------------

/** The Executive Report as the document downloaded as DOCX or PDF. */
export function executiveReportDocument(report: ExecutiveReport, preparedBy?: string): DocModel {
  const { project, contract, progress, financial } = report;
  const blocks: DocBlock[] = [
    ...(report.header ? headerBlocks(report.header) : []),
    { type: "title", text: EXECUTIVE_REPORT_TITLE.toUpperCase() },
    { type: "subtitle", text: project.title },
    { type: "subtitle", text: `As of ${longDate(report.as_of)}` },
    { type: "heading", text: "Summary" },
    { type: "paragraph", text: executiveSummary(report) },
    { type: "heading", text: "Project Details" },
    {
      type: "fields",
      rows: [
        ["Project", project.title],
        ["Project ID", project.project_id],
        ["Location", project.location],
        ["Contractor", project.contractor || "—"],
        ["Original Contract Amount", money(contract.original_contract_amount)],
        ["Revised Contract Amount", contract.change_order ? money(contract.revised_contract_amount) : "No change order"],
        ["Effectivity Date", longDate(contract.effectivity_date)],
        ["Original / Revised Expiry Date", `${longDate(contract.original_expiry_date)} / ${longDate(contract.revised_expiry_date)}`],
        ["Suspension / Time Extension", `${days(contract.suspension_days)} / ${days(contract.extension_days)}`],
        ["Contract Time Elapsed", `${contract.contract_time_elapsed} of ${contract.revised_contract_days} C.D. (${pct(contract.percent_time_elapsed)})`],
      ],
    },
    { type: "heading", text: "Physical Accomplishment (actual based on the SWA)" },
    {
      type: "table",
      columns: [
        { label: "Planned", width: 1, align: "right" },
        { label: "Actual (SWA)", width: 1, align: "right" },
        { label: "Slippage", width: 1, align: "right" },
        { label: "This Period (SWA)", width: 1, align: "right" },
        { label: "Status", width: 1.6 },
      ],
      rows: [[
        pct(progress.planned_percent), pct(progress.actual_percent), progress.status ? signedPct(progress.slippage) : "—",
        pct(progress.this_period_percent), statusText(report),
      ]],
    },
    {
      type: "paragraph",
      text: `This period: ${longDate(report.period_start)} to ${longDate(report.as_of)}. Previous accomplishment ${pct(progress.previous_percent)}; this period ${pct(progress.this_period_percent)}; to date ${pct(progress.actual_percent)}.`,
    },
    { type: "heading", text: "Financial Accomplishment (SWA)" },
    {
      type: "fields",
      rows: [
        ["Total Contract Cost", money(financial.total_contract_cost)],
        ["Previous", money(financial.cost_previous)],
        ["This Period", money(financial.cost_this_period)],
        ["To Date", `${money(financial.cost_to_date)} (${pct(financial.cost_percent)})`],
        ["Balance to Date", money(financial.cost_balance)],
      ],
    },
  ];

  if (report.work_groups.length > 0) {
    const sum = (key: "amount" | "weight" | "percent_to_date" | "cost_to_date" | "cost_balance") => report.work_groups.reduce((total, group) => total + group[key], 0);
    blocks.push(
      { type: "heading", text: "Accomplishment by Work Group (SWA)" },
      {
        type: "table",
        columns: [
          { label: "Work Group", width: 3 },
          { label: "Wt.%", width: 1, align: "right" },
          { label: "% To Date", width: 1.1, align: "right" },
          { label: "Group Done", width: 1.1, align: "right" },
          { label: "Cost To Date", width: 1.8, align: "right" },
          { label: "Balance", width: 1.8, align: "right" },
        ],
        rows: [
          ...report.work_groups.map((group) => [
            group.label, pct(group.weight), pct(group.percent_to_date), pct(group.accomplished),
            moneyFormat.format(group.cost_to_date), moneyFormat.format(group.cost_balance),
          ]),
          ["Total", pct(sum("weight")), pct(sum("percent_to_date")), sum("weight") > 0 ? pct((sum("percent_to_date") / sum("weight")) * 100) : "—",
            moneyFormat.format(sum("cost_to_date")), moneyFormat.format(sum("cost_balance"))],
        ],
        boldLastRow: true,
      },
    );
  }

  blocks.push({ type: "heading", text: "Activities Needing Attention" });
  if (report.attention.length === 0) {
    blocks.push({ type: "paragraph", text: "No activity is delayed or behind schedule." });
  } else {
    blocks.push({
      type: "table",
      columns: [
        { label: "Code", width: 0.8 },
        { label: "Activity", width: 3 },
        { label: "Planned", width: 1, align: "right" },
        { label: "Actual", width: 1, align: "right" },
        { label: "Slippage", width: 1, align: "right" },
        { label: "Delay", width: 0.9, align: "right" },
        { label: "Forecast Finish", width: 1.5 },
      ],
      rows: report.attention.map((activity) => [
        activity.code, `${activity.description}${activity.is_critical ? " (critical)" : ""}`, pct(activity.planned_percent),
        pct(activity.actual_percent), signedPct(activity.slippage), activity.delay_days > 0 ? `${activity.delay_days} d` : "—",
        activity.forecast_finish ? longDate(activity.forecast_finish) : "—",
      ]),
    });
  }

  if (report.recommendations.length > 0) blocks.push({ type: "heading", text: "Recommendations" }, { type: "bullets", items: report.recommendations });
  blocks.push(
    {
      type: "paragraph",
      text: `Basis: the actual accomplishment is the total "% To Date" of the Statement of Work Accomplished (SWA) as of ${longDate(report.as_of)}, `
        + "each BOQ item's quantity done weighted by its share of the contract cost; the planned accomplishment is from the PERT-CPM baseline. "
        + "Computed from the project's verified Daily Logbooks.",
    },
  );
  if (report.closing) blocks.push(...closingBlocks(report.closing));
  else blocks.push({ type: "paragraph", text: `Prepared by: ${preparedBy ? preparedBy : "______________________________"}\nProject Manager` });
  return { title: `${EXECUTIVE_REPORT_TITLE} - ${project.title}`, blocks };
}

export function executiveReportFileName(report: ExecutiveReport, extension: "docx" | "pdf"): string {
  return fileName([EXECUTIVE_REPORT_TITLE, report.project.project_id, report.as_of], extension);
}

// --- Memoranda letters ------------------------------------------------------------------------------------
// The memoranda are plain-text letters (services/dss_documents.py): the head (letterhead lines,
// date, address, "Subject: ...", salutation, separated by blank lines), the body (paragraphs; a
// section starts with a "Heading:" line; lists are numbered or indented; tables keep their
// columns) and the closing. Downloaded, they take the Executive Report's layout.

/** The letter head as blocks: the letterhead centred, then the date, address, subject and salutation. */
export function headerBlocks(header: string): DocBlock[] {
  const parts = header.split(/\n\s*\n/).map((part) => part.trim()).filter(Boolean);
  if (parts.length === 0) return [];
  const [letterhead, ...rest] = parts;
  const lines = letterhead.split("\n").map((line) => line.trim()).filter(Boolean);
  const blocks: DocBlock[] = lines.map((line, index) => (index === 1 ? { type: "title", text: line } : { type: "subtitle", text: line }));
  for (const part of rest) {
    const subject = /^Subject:\s*([\s\S]*)$/.exec(part);
    blocks.push(subject ? { type: "paragraph", text: `SUBJECT: ${subject[1].replace(/\s+/g, " ")}`, bold: true } : { type: "paragraph", text: part.split("\n").map((line) => line.trim()).join("\n") });
  }
  return blocks;
}

/** The closing ("Respectfully yours," and the office), kept line by line. */
export function closingBlocks(closing: string): DocBlock[] {
  return [{ type: "paragraph", text: closing.trim().replace(/\n{3,}/g, "\n\n") }];
}

const TABLE_LINE = /\S {2,}\S/; // columns: two or more spaces between words
const LIST_ITEM = /^\s*(?:\d+[.)]|[-*\u2022])\s+/;

/** The letter's body as headings, paragraphs, lists and (fixed-width) tables. */
export function bodyBlocks(body: string): DocBlock[] {
  const blocks: DocBlock[] = [];
  for (const chunk of body.replace(/\r/g, "").split(/\n\s*\n/)) {
    let lines = chunk.split("\n").filter((line) => line.trim());
    if (lines.length === 0) continue;
    const first = lines[0].trim();
    if (/^[^\s].{0,90}:$/.test(first) && !LIST_ITEM.test(lines[0])) {
      blocks.push({ type: "heading", text: first.slice(0, -1) });
      lines = lines.slice(1);
      if (lines.length === 0) continue;
    }
    if (lines.some((line) => TABLE_LINE.test(line.trim()) && !LIST_ITEM.test(line))) {
      const indent = Math.min(...lines.map((line) => line.length - line.trimStart().length));
      blocks.push({ type: "preformatted", text: lines.map((line) => line.slice(indent)).join("\n") });
    } else if (lines.some((line) => LIST_ITEM.test(line))) {
      const items: string[] = [];
      for (const line of lines) {
        if (LIST_ITEM.test(line) || items.length === 0) items.push(line.replace(LIST_ITEM, "").trim());
        else items[items.length - 1] += ` ${line.trim()}`;
      }
      blocks.push({ type: "bullets", items });
    } else {
      blocks.push({ type: "paragraph", text: lines.map((line) => line.trim()).join(" ") });
    }
  }
  return blocks;
}

type LetterLike = {
  title: string; subject: string | null; header: string | null; letter: string | null; body: string | null;
  memo_date: string | null; as_of: string | null; status: string;
};

/** A memorandum letter (as sent, or the draft's preview) in the Executive Report's layout:
 *  letter head, the document's title and date, the body's sections and the closing. */
export function letterDocument(item: LetterLike, closing?: string | null): DocModel {
  const letter = (item.letter ?? "").replace(/\r/g, "");
  let header = item.header;
  let body = item.body ?? "";
  let close = closing ?? null;
  if (letter) {
    // The letter as sent: head, body and closing in one text.
    if (header && letter.startsWith(header)) {
      const after = letter.slice(header.length).replace(/^\n+/, "");
      const at = after.lastIndexOf("Respectfully yours,");
      body = at >= 0 ? after.slice(0, at) : after;
      close = at >= 0 ? after.slice(at) : close;
    } else {
      const at = letter.lastIndexOf("Respectfully yours,");
      const salutation = letter.search(/\n(Dear [^\n]*:)\n/);
      if (salutation >= 0) {
        const end = letter.indexOf("\n", salutation + 1);
        header = letter.slice(0, end);
        body = letter.slice(end + 1, at >= 0 ? at : undefined);
      } else body = at >= 0 ? letter.slice(0, at) : letter;
      close = at >= 0 ? letter.slice(at) : close;
    }
  }
  const dated = item.memo_date ?? item.as_of;
  const blocks: DocBlock[] = [
    ...(header ? headerBlocks(header) : []),
    { type: "title", text: item.title.toUpperCase() },
    ...(dated ? [{ type: "subtitle" as const, text: `${item.memo_date ? "For" : "As of"} ${longDate(dated)}` }] : []),
    ...bodyBlocks(body),
    ...(close ? closingBlocks(close) : []),
  ];
  return { title: item.subject ?? item.title, blocks };
}

export function letterFileName(item: LetterLike, extension: "docx" | "pdf"): string {
  return fileName([item.title, item.memo_date ?? item.as_of, item.status === "sent" ? null : "draft"], extension);
}
