// The SWA (Statement of Work Accomplished) the manager uploads as Excel (/api/projects/{id}/swa):
// the backend reads it exactly as encoded (nothing is computed or filled in), checks it against the
// PERT-CPM and the verified site logs (warnings; an SWA of another project or one without its
// printed total accomplishment to date is refused), and progress then takes the latest SWA on or
// before a date as the only actual (planned stays the PERT-CPM's; slippage = actual - planned).
// No framework imports, so these helpers are unit-tested.

export type SwaCheck = { level: "error" | "warning"; code: string; message: string; count: number };

/** The SWA's figures as printed on it (null: not encoded). actual_percent is null only when the
 *  printed total is missing, and such an SWA cannot be saved. */
export type SwaComputed = {
  actual_percent: number | null;
  /** "quantities": an older upload whose total was computed before the SWA was kept as encoded. */
  actual_from: "printed_total" | "quantities";
  this_period_percent: number | null;
  previous_percent: number | null;
  total_contract_amount: number | null;
  items: number;
};

export type SwaPreview = {
  filename: string;
  file_hash: string;
  as_of: string;
  detected: { project_title?: string; reporting_period?: string; as_of?: string };
  sheet: string;
  /** Every sheet of the workbook with the SWA table (one workbook updated monthly may have a sheet per month). */
  sheets: { name: string; as_of: string | null }[];
  /** The SWAs already saved for this reporting date: saving replaces them. */
  replaces: SwaUpload[];
  computed: SwaComputed;
  checks: SwaCheck[];
  can_save: boolean;
  planned_percent: number | null;
  /** As encoded: a blank cell is null. percent_done: the item's weighted % to date read against its Wt.%. */
  items: { item_no: string; description: string; unit: string; quantity: number | null; to_date: number | null; percent_done: number | null; weight: number | null }[];
};

export type SwaUpload = {
  id: string;
  as_of: string;
  filename: string;
  actual_percent: number;
  this_period_percent: number | null;
  items: number;
  actual_from: "printed_total" | "quantities";
  checks: SwaCheck[];
  uploaded_by: string;
  uploaded_at: string;
  /** The original Excel is kept (false for SWAs uploaded before files were kept). */
  has_file?: boolean;
};

/** A saved SWA opened from the list: its figures, checks and the items as read (the file itself is not kept). */
export type SwaDetail = Omit<SwaUpload, "items"> & {
  sheet: string;
  detected: SwaPreview["detected"];
  computed: SwaComputed;
  planned_percent: number | null;
  items: SwaPreview["items"];
};

export function parseSwaDetail(raw: unknown): SwaDetail | null {
  const [upload] = parseSwaUploads([raw]) ?? [];
  if (!upload || !isObject(raw) || !isObject(raw.computed)) return null;
  return {
    ...upload,
    sheet: typeof raw.sheet === "string" ? raw.sheet : "",
    detected: isObject(raw.detected) ? (raw.detected as SwaPreview["detected"]) : {},
    computed: raw.computed as unknown as SwaComputed,
    planned_percent: typeof raw.planned_percent === "number" ? raw.planned_percent : null,
    items: Array.isArray(raw.items) ? (raw.items as SwaPreview["items"]) : [],
  };
}

/** Only the manager uploads, lists and deletes SWAs (the backend checks again). */
export const canUploadSwa = (role: string) => role === "manager";

export type ReportingPeriod = { as_of: string; label: string };

/** The PERT-CPM's dates (its first activity's start to its last one's finish): the SWA's months
 *  follow them. null without a schedule (the project's own dates are used instead). */
export function scheduleRange(activities: { planned_start: string; planned_finish: string }[]): { start: string; end: string } | null {
  const starts = activities.map((activity) => activity.planned_start).filter(Boolean).sort();
  const ends = activities.map((activity) => activity.planned_finish).filter(Boolean).sort();
  return starts.length && ends.length ? { start: starts[0], end: ends[ends.length - 1] } : null;
}

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const iso = (year: number, month: number, day: number) => `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;

/**
 * The monthly SWA's reporting periods, newest first: the first from the project's start to the end
 * of that month ("February 25-28, 2026"), then each calendar month ("March 1-31, 2026"), until the
 * project's end. Only periods that have ended by today, plus the month in progress up to today
 * ("November 1-26, 2026 (to date)"), since an SWA's reporting date cannot be after today. as_of is
 * the period's last day (the SWA's reporting date). Dates are "YYYY-MM-DD".
 */
export function reportingPeriods(start: string, today: string, end?: string | null): ReportingPeriod[] {
  const parse = (value: string) => /^(\d{4})-(\d{2})-(\d{2})/.exec(value)?.slice(1).map(Number);
  const first = parse(start);
  const now = parse(today);
  if (!first || !now) return [];
  const last = end ? parse(end) : undefined;
  const stop = last && iso(last[0], last[1], last[2]) < today ? iso(last[0], last[1], last[2]) : today;
  const periods: ReportingPeriod[] = [];
  let [year, month, day] = first;
  while (iso(year, month, day) <= stop && periods.length < 240) {
    const monthEnd = new Date(Date.UTC(year, month, 0)).getUTCDate();
    let close = iso(year, month, monthEnd);
    let note = "";
    if (close > stop) {
      close = stop;
      if (stop === today) note = " (to date)";
    }
    const closeDay = Number(close.slice(8));
    periods.push({ as_of: close, label: `${MONTH_NAMES[month - 1]} ${day}-${closeDay}, ${year}${note}` });
    month += 1;
    if (month > 12) { month = 1; year += 1; }
    day = 1;
  }
  return periods.reverse();
}

/** The uploaded SWA's original Excel file (downloaded). */
export const swaFileUrl = (projectId: string, uploadId: string) =>
  `/api/projects/${encodeURIComponent(projectId)}/swa/${encodeURIComponent(uploadId)}/file`;

/** The page that shows the uploaded SWA's Excel as Excel shows it. */
export const swaViewPath = (projectId: string, uploadId: string) =>
  `/dashboard/projects/${encodeURIComponent(projectId)}/swa/${encodeURIComponent(uploadId)}`;

export function swaUrl(projectId: string, part?: "preview" | string): string {
  const base = `/api/projects/${encodeURIComponent(projectId)}/swa`;
  return part ? `${base}/${encodeURIComponent(part)}` : base;
}

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null;
const isCheck = (value: unknown): value is SwaCheck =>
  isObject(value) && (value.level === "error" || value.level === "warning") && typeof value.message === "string";

export function parseSwaPreview(raw: unknown): SwaPreview | null {
  if (!isObject(raw) || typeof raw.file_hash !== "string" || typeof raw.as_of !== "string" || !isObject(raw.computed)) return null;
  return {
    ...(raw as unknown as SwaPreview),
    checks: Array.isArray(raw.checks) ? raw.checks.filter(isCheck) : [],
    items: Array.isArray(raw.items) ? (raw.items as SwaPreview["items"]) : [],
    detected: isObject(raw.detected) ? (raw.detected as SwaPreview["detected"]) : {},
    sheets: Array.isArray(raw.sheets) ? raw.sheets.filter((item): item is { name: string; as_of: string | null } => isObject(item) && typeof item.name === "string")
      .map((item) => ({ name: item.name, as_of: typeof item.as_of === "string" ? item.as_of : null })) : [],
    replaces: parseSwaUploads(raw.replaces) ?? [],
    can_save: raw.can_save === true,
  };
}

export function parseSwaUploads(raw: unknown): SwaUpload[] | null {
  if (!Array.isArray(raw)) return null;
  return raw.filter((item): item is SwaUpload => isObject(item) && typeof item.id === "string" && typeof item.as_of === "string" && typeof item.actual_percent === "number")
    .map((item) => ({ ...item, checks: Array.isArray(item.checks) ? item.checks.filter(isCheck) : [] }));
}

export const percent = (value: number | null | undefined) => (value === null || value === undefined ? "—" : `${value.toFixed(2)}%`);

/** Slippage = actual - planned ("+1.25%" / "-39.30%"), or "—" without a planned %. */
export function slippageText(actual: number, planned: number | null): string {
  if (planned === null) return "—";
  const value = actual - planned;
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

/** "2 warnings" / "1 problem, 3 warnings" / "No problems found". */
export function checksSummary(checks: SwaCheck[]): string {
  const errors = checks.filter((check) => check.level === "error").length;
  const warnings = checks.length - errors;
  const part = (count: number, one: string, many: string) => (count ? `${count} ${count === 1 ? one : many}` : "");
  return [part(errors, "problem", "problems"), part(warnings, "warning", "warnings")].filter(Boolean).join(", ") || "No problems found";
}
